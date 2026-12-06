from __future__ import annotations

import contextlib
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Iterator, Sequence
from copy import deepcopy
from dataclasses import dataclass
from itertools import chain
from threading import Event, Lock
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    cast,
    overload,
    override,
)

from eventsourcing.common import ClosingContextManager, Environment, WorksWithDecisions
from eventsourcing.domain import (
    NIL_UUID_STR,
    GenericCommandSlice,
    GenericEnduringObject,
    GenericGroup,
    GenericPerspective,
    GenericQuerySlice,
    Selector,
    Streamed,
    Tagged,
    evolve_aggregate,
)
from eventsourcing.errors import (
    EventSourcingError,
    MapperDeserialisationError,
    ProgrammingError,
)
from eventsourcing.metadata import null_metadata_in_context
from eventsourcing.persistence.common import (
    AbstractMapper,
    AbstractTrackingRecorder,
    AbstractTranscoder,
    TrackingInfo,
)
from eventsourcing.persistence.dcb import (
    AbstractDcbRecorder,
    AbstractDcbSubscription,
    DcbEventStore,
    DcbInfrastructureFactory,
    DcbQuery,
    DcbQueryItem,
    NotFoundError,
    TaggedDecisionMapper,
)
from eventsourcing.persistence.streams import (
    AbstractApplicationRecorder,
    AbstractApplicationRecorderSubscription,
    AbstractProcessRecorder,
    EventStore,
    InfrastructureFactory,
    Notification,
    StoredEvent,
    StreamedDecisionMapper,
)
from eventsourcing.types import (
    CollectorProtocol,
    EnvelopeProtocol,
    MutableAggregateProtocol,
    MutatorProtocol,
    Projector,
    SnapshotProtocol,
    StreamedProtocol,
)
from eventsourcing.utils import (
    EnvType,
    strtobool,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from typing import Self


class Cache[KT, VT]:
    def __init__(self) -> None:
        self.cache: dict[KT, Any] = {}

    def get(self, key: KT, *, evict: bool = False) -> VT:
        if evict:
            return self.cache.pop(key)
        return self.cache[key]

    def put(self, key: KT, value: VT | None) -> None:
        if value is not None:
            self.cache[key] = value


class LRUCache[KT, VT](Cache[KT, VT]):
    """Size limited caching that tracks accesses by recency.

    This is basically copied from functools.lru_cache. But
    we need to know when there was a cache hit, so we can
    fast-forward the aggregate with new stored events.
    """

    sentinel = object()  # unique object used to signal cache misses
    PREV, NEXT, KEY, RESULT = 0, 1, 2, 3  # names for the link fields

    def __init__(self, maxsize: int):
        # Constants shared by all lru cache instances:
        super().__init__()
        self.maxsize = maxsize
        self.full = False
        self.lock = Lock()  # because linkedlist updates aren't threadsafe
        self.root: list[Any] = []  # root of the circular doubly linked list
        self.clear()

    def clear(self) -> None:
        self.root[:] = [
            self.root,
            self.root,
            None,
            None,
        ]  # initialize by pointing to self

    @override
    def get(self, key: KT, *, evict: bool = False) -> VT:
        with self.lock:
            link = self.cache.get(key)
            if link is not None:
                link_prev, link_next, _key, result = link
                if not evict:
                    # Move the link to the front of the circular queue.
                    link_prev[self.NEXT] = link_next
                    link_next[self.PREV] = link_prev
                    last = self.root[self.PREV]
                    last[self.NEXT] = self.root[self.PREV] = link
                    link[self.PREV] = last
                    link[self.NEXT] = self.root
                else:
                    # Remove the link.
                    link_prev[self.NEXT] = link_next
                    link_next[self.PREV] = link_prev
                    del self.cache[key]
                    self.full = self.cache.__len__() >= self.maxsize

                return result
            raise KeyError

    @override
    def put(self, key: KT, value: VT | None) -> Any | None:
        evicted_key = None
        evicted_value = None
        with self.lock:
            link = self.cache.get(key)
            if link is not None:
                # Set value.
                link[self.RESULT] = value
                # Move the link to the front of the circular queue.
                link_prev, link_next, _key, _ = link
                link_prev[self.NEXT] = link_next
                link_next[self.PREV] = link_prev
                last = self.root[self.PREV]
                last[self.NEXT] = self.root[self.PREV] = link
                link[self.PREV] = last
                link[self.NEXT] = self.root
            elif self.full:
                # Use the old root to store the new key and result.
                oldroot = self.root
                oldroot[self.KEY] = key
                oldroot[self.RESULT] = value
                # Empty the oldest link and make it the new root.
                # Keep a reference to the old key and old result to
                # prevent their ref counts from going to zero during the
                # update. That will prevent potentially arbitrary object
                # clean-up code (i.e. __del__) from running while we're
                # still adjusting the links.
                self.root = oldroot[self.NEXT]
                evicted_key = self.root[self.KEY]
                evicted_value = self.root[self.RESULT]
                self.root[self.KEY] = self.root[self.RESULT] = None
                # Now update the cache dictionary.
                del self.cache[evicted_key]
                # Save the potentially reentrant cache[key] assignment
                # for last, after the root and links have been put in
                # a consistent state.
                self.cache[key] = oldroot
            else:
                # Put result in a new link at the front of the queue.
                last = self.root[self.PREV]
                link = [last, self.root, key, value]
                last[self.NEXT] = self.root[self.PREV] = self.cache[key] = link
                # Use the __len__() bound method instead of the len() function
                # which could potentially be wrapped in an lru_cache itself.
                self.full = self.cache.__len__() >= self.maxsize
        return evicted_key, evicted_value


class Repository[TDecision](WorksWithDecisions[TDecision]):
    """Reconstructs aggregates from events in an
    :class:`~eventsourcing.persistence.EventStore`,
    possibly using snapshot store to avoid replaying
    all events.
    """

    FASTFORWARD_LOCKS_CACHE_MAXSIZE = 50

    def __init__(
        self,
        event_store: EventStore[TDecision],
        *,
        snapshot_store: EventStore[TDecision] | None = None,
        cache_maxsize: int | None = None,
        fastforward: bool = True,
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ):
        """Initialises repository with given event store (an
        :class:`~eventsourcing.persistence.EventStore` for aggregate
        :class:`~eventsourcing.domain.Streamed` objects)
        and optionally a snapshot store (an
        :class:`~eventsourcing.persistence.EventStore` for aggregate
        :class:`~eventsourcing.domain.Snapshot` objects).
        """
        self.event_store = event_store
        self.snapshot_store = snapshot_store

        if cache_maxsize is None:
            self.cache: Cache[str, Any] | None = None
        elif cache_maxsize <= 0:
            self.cache = Cache()
        else:
            self.cache = LRUCache(maxsize=cache_maxsize)
        self.fastforward = fastforward
        self.fastforward_skipping = fastforward_skipping
        self.deepcopy_from_cache = deepcopy_from_cache

        # Because fast-forwarding a cached aggregate isn't thread-safe.
        self._fastforward_locks_lock = Lock()
        self._fastforward_locks_cache: LRUCache[str, Lock] = LRUCache(
            maxsize=self.FASTFORWARD_LOCKS_CACHE_MAXSIZE
        )
        self._fastforward_locks_inuse: dict[str, tuple[Lock, int]] = {}

    @overload
    def get[TState: MutableAggregateProtocol[Any]](
        self,
        aggregate_id: str,
        aggregate_cls: type[TState],
        *,
        version: int | None = None,
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ) -> TState:
        """
        OVERLOAD 1: No projector provided.
        TState is STRICTLY BOUND to MutableAggregateProtocol.
        """

    @overload
    def get[TState](
        self,
        aggregate_id: str,
        *,
        version: int | None = None,
        projector: Projector[TState, Streamed[TDecision]],
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ) -> TState:
        """
        OVERLOAD 2: Custom projector provided (no class).
        TState is UNBOUND (can be immutable, read model, etc.).
        """

    @overload
    def get[TState](
        self,
        aggregate_id: str,
        aggregate_cls: type[TState] | None,
        *,
        version: int | None = None,
        projector: Projector[TState, Streamed[TDecision]],
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ) -> TState:
        """
        OVERLOAD 3: Both provided.
        TState is UNBOUND.
        """

    def get[TState](
        self,
        aggregate_id: str,
        aggregate_cls: type[TState] | None = None,
        *,
        version: int | None = None,
        projector: Projector[TState, Streamed[TDecision]] | None = None,
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ) -> TState:
        """Reconstructs an :class:`~eventsourcing.domain.GenericAggregate` for a
        given ID from stored events, optionally at a particular version.
        """

        # Need to know what type of thing we are dealing with, either from
        # the `aggregate_cls` or from a custom projector function.
        if aggregate_cls is None and projector is None:
            msg = (
                "Please supply either a mutable aggregate "
                "class or a projector function for the aggregate"
            )
            raise ProgrammingError(msg)

        if projector is None:
            # Safely cast evolve_aggregate to match the unbounded TState signature.
            # This is perfectly safe at runtime because Overload 1 guarantees that
            # if we get to this block, TState IS actually a MutableAggregateProtocol.
            projector = cast(Projector[TState, Streamed[TDecision]], evolve_aggregate)

        if self.cache and version is None:
            try:
                # Look for aggregate in the cache.
                aggregate = self.cache.get(aggregate_id)
            except KeyError:
                # Reconstruct aggregate from stored events.
                aggregate = self._reconstruct_aggregate(
                    aggregate_id, aggregate_cls, None, projector
                )
                # Put aggregate in the cache.
                self.cache.put(aggregate_id, aggregate)
            else:
                if self.fastforward:
                    # Fast-forward cached aggregate.
                    fastforward_lock = self._use_fastforward_lock(aggregate_id)
                    # TODO: Should this be 'fastforward or self.fastforward_skipping'?
                    blocking = not (fastforward_skipping or self.fastforward_skipping)
                    try:
                        if fastforward_lock.acquire(blocking=blocking):
                            try:
                                new_events = self.event_store.get(
                                    stream_id=aggregate_id, gt=aggregate.version
                                )
                                _aggregate = projector(
                                    aggregate,
                                    new_events,
                                )
                                if _aggregate is None:
                                    raise AggregateNotFoundError(aggregate_id)
                                aggregate = _aggregate
                            finally:
                                fastforward_lock.release()
                    finally:
                        self._disuse_fastforward_lock(aggregate_id)

            # Copy mutable aggregates for commands, so bad mutations don't corrupt.
            if deepcopy_from_cache and self.deepcopy_from_cache:
                aggregate = deepcopy(aggregate)
        else:
            # Reconstruct historical version of aggregate from stored events.
            aggregate = self._reconstruct_aggregate(
                aggregate_id, aggregate_cls, version, projector
            )
        return aggregate

    def _reconstruct_aggregate[TState](
        self,
        aggregate_id: str,
        aggregate_cls: type[TState] | None,
        version: int | None,
        projector: Projector[TState, Streamed[TDecision]],
    ) -> TState:
        gt: int | None = None

        if self.snapshot_store is not None:
            # Try to get a snapshot.
            snapshots = list(
                self.snapshot_store.get(
                    stream_id=aggregate_id,
                    desc=True,
                    limit=1,
                    lte=version,
                ),
            )
            if snapshots:
                gt = snapshots[0].stream_position
        else:
            snapshots = list[Streamed[TDecision]]()

        # Get aggregate events.
        aggregate_events = self.event_store.get(
            stream_id=aggregate_id,
            gt=gt,
            lte=version,
        )

        # Reconstruct the aggregate from its events.
        initial: TState | None = (
            aggregate_cls.__new__(aggregate_cls)
            if aggregate_cls and projector is evolve_aggregate
            else None
        )

        iterable_of_events = chain(snapshots, aggregate_events)

        aggregate = projector(
            initial,
            iterable_of_events,
        )

        # Raise exception if "not found".
        if aggregate is None or getattr(aggregate, "id", NIL_UUID_STR) == NIL_UUID_STR:
            msg = f"Aggregate {aggregate_id!r} version {version!r} not found."
            raise AggregateNotFoundError(msg)
        # Return the aggregate.
        return aggregate

    def _use_fastforward_lock(self, aggregate_id: str) -> Lock:
        lock: Lock | None = None
        with self._fastforward_locks_lock:
            num_users = 0
            with contextlib.suppress(KeyError):
                lock, num_users = self._fastforward_locks_inuse[aggregate_id]
            if lock is None:
                with contextlib.suppress(KeyError):
                    lock = self._fastforward_locks_cache.get(aggregate_id, evict=True)
            if lock is None:
                lock = Lock()
            num_users += 1
            self._fastforward_locks_inuse[aggregate_id] = (lock, num_users)
            return lock

    def _disuse_fastforward_lock(self, aggregate_id: str) -> None:
        with self._fastforward_locks_lock:
            lock_, num_users = self._fastforward_locks_inuse[aggregate_id]
            num_users -= 1
            if num_users == 0:
                del self._fastforward_locks_inuse[aggregate_id]
                self._fastforward_locks_cache.put(aggregate_id, lock_)
            else:
                self._fastforward_locks_inuse[aggregate_id] = (lock_, num_users)

    # TODO: We can't do this unless `item` has either a class or a projector function?
    # def __contains__(self, item: str) -> bool:
    #     """Tests to see if an aggregate exists in the repository."""
    #     try:
    #         self.get(aggregate_id=item)
    #     except AggregateNotFoundError:
    #         return False
    #     else:
    #         return True


@dataclass(frozen=True)
class Section:
    """Frozen dataclass that represents a section from a :class:`NotificationLog`.
    The :data:`items` attribute contains a list of
    :class:`~eventsourcing.persistence.Notification` objects.
    The :data:`id` attribute is the section ID, two integers
    separated by a comma that described the first and last
    notification ID that are included in the section.
    The :data:`next_id` attribute describes the section ID
    of the next section, and will be set if the section contains
    as many notifications as were requested.

    Constructor arguments:

    :param Optional[str] id: section ID of this section e.g. "1,10"
    :param list[Notification] items: a list of event notifications
    :param Optional[str] next_id: section ID of the following section
    """

    id: str | None
    items: Sequence[Notification]
    next_id: str | None


class NotificationLog(ABC):
    """Abstract base class for notification logs."""

    @abstractmethod
    def __getitem__(self, section_id: str) -> Section:
        """Returns a :class:`Section` of
        :class:`~eventsourcing.persistence.Notification` objects
        from the notification log.
        """

    @abstractmethod
    def select(
        self,
        start: int | None,
        limit: int,
        stop: int | None = None,
        topics: Sequence[str] = (),
        *,
        inclusive_of_start: bool = True,
    ) -> Sequence[Notification]:
        """Returns a selection of
        :class:`~eventsourcing.persistence.Notification` objects
        from the notification log.
        """


class LocalNotificationLog(NotificationLog):
    """Notification log that presents sections of event notifications
    retrieved from an :class:`~eventsourcing.persistence.ApplicationRecorder`.
    """

    DEFAULT_SECTION_SIZE = 10

    def __init__(
        self,
        recorder: AbstractApplicationRecorder,
        section_size: int = DEFAULT_SECTION_SIZE,
    ):
        """Initialises a local notification object with given
        :class:`~eventsourcing.persistence.ApplicationRecorder`
        and an optional section size.

        Constructor arguments:

        :param AbstractApplicationRecorder recorder: application recorder from
            which event notifications will be selected
        :param int section_size: number of notifications to include in a section

        """
        self.recorder = recorder
        self.section_size = section_size

    @override
    def __getitem__(self, section_id: str) -> Section:
        """Returns a :class:`Section` of event notifications
        based on the requested section ID. The section ID of
        the returned section will describe the event
        notifications that are actually contained in
        the returned section, and may vary from the
        requested section ID if there are fewer notifications
        in the recorder than were requested, or if there
        are gaps in the sequence of recorded event notification.
        """
        # Interpret the section ID.
        parts = section_id.split(",")
        part1 = int(parts[0])
        part2 = int(parts[1])
        start = max(1, part1)
        limit = min(max(0, part2 - start + 1), self.section_size)

        # Select notifications.
        notifications = self.select(start, limit)

        # Get next section ID.
        actual_section_id: str | None
        next_id: str | None
        if len(notifications):
            last_notification_id = notifications[-1].id
            actual_section_id = self.format_section_id(
                notifications[0].id, last_notification_id
            )
            if len(notifications) == limit:
                next_id = self.format_section_id(
                    last_notification_id + 1, last_notification_id + limit
                )
            else:
                next_id = None
        else:
            actual_section_id = None
            next_id = None

        # Return a section of the notification log.
        return Section(
            id=actual_section_id,
            items=notifications,
            next_id=next_id,
        )

    @override
    def select(
        self,
        start: int | None,
        limit: int,
        stop: int | None = None,
        topics: Sequence[str] = (),
        *,
        inclusive_of_start: bool = True,
    ) -> Sequence[Notification]:
        """Returns a selection of
        :class:`~eventsourcing.persistence.Notification` objects
        from the notification log.
        """
        if limit > self.section_size:
            msg = (
                f"Requested limit {limit} greater than section size {self.section_size}"
            )
            raise ValueError(msg)
        return self.recorder.select_notifications(
            start=start,
            limit=limit,
            stop=stop,
            topics=topics,
            inclusive_of_start=inclusive_of_start,
        )

    @staticmethod
    def format_section_id(first_id: int, last_id: int) -> str:
        return f"{first_id},{last_id}"


class ProcessingEvent[TDecision]:
    """Keeps together a :class:`~eventsourcing.persistence.Tracking`
    object, which represents the position of a domain event notification
    in the notification log of a particular application, and the
    new domain events that result from processing that notification.
    """

    def __init__(self, tracking: TrackingInfo | None = None):
        """Initialises the process event with the given tracking object."""
        self.tracking = tracking
        self.events = list[Streamed[TDecision]]()
        self.aggregates = dict[str, MutableAggregateProtocol[StreamedProtocol[Any]]]()
        self.saved_kwargs: dict[Any, Any] = {}

    def collect_new_envelopes(
        self,
        *objs: CollectorProtocol[Streamed[TDecision]] | Streamed[TDecision] | None,
        **kwargs: Any,
    ) -> None:
        """Collects pending domain events from the given aggregate."""
        for obj in objs:
            if obj is None:
                continue
            if isinstance(obj, EnvelopeProtocol):
                self.events.append(obj)
            else:
                if isinstance(obj, CollectorProtocol):
                    for event in obj.collect_new_envelopes():
                        self.events.append(event)
                if isinstance(obj, MutableAggregateProtocol):
                    self.aggregates[obj.id] = obj

        self.saved_kwargs.update(kwargs)


class AbstractApplicationSubscription[TEnvelope: EnvelopeProtocol[Any]](
    Iterator[tuple[TEnvelope, TrackingInfo]],
    ABC,
):
    @override
    def __iter__(self) -> Self:
        return self

    @abstractmethod
    @override
    def __next__(self) -> tuple[TEnvelope, TrackingInfo]:
        pass

    @abstractmethod
    def stop(self) -> None:
        pass

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object, **kwargs: Any) -> None:
        self.stop()

    def __del__(self) -> None:
        """Stops the stored event subscription."""
        with contextlib.suppress(AttributeError):
            self.stop()


class BoundedContext:
    default_context_name: ClassVar[str]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "default_context_name" not in cls.__dict__:
            cls.default_context_name = cls.__name__
        if "env" in cls.__dict__:
            msg = f"Setting 'env' on {cls} is deprecated"
            raise ProgrammingError(msg)

    def __init__(self, *, env: EnvType | None = None, context_name: str | None = None):
        self.environment = self.construct_environment(
            name=context_name or self.default_context_name, env=env
        )

    def construct_environment(
        self, *, name: str, env: EnvType | None = None
    ) -> Environment:
        """
        Gathers environment attributes, prioritising given attributes over operating
        system environment variables over environment attributes defined on the class.
        """
        return Environment.with_os_environ(name, env)


class SupportsTranscoding[TDecision](ABC):
    @abstractmethod
    def construct_transcoder(self) -> AbstractTranscoder[TDecision]: ...


class SupportsApplicationSubscriptions[
    TDecision,
    TApplicationSubscription: AbstractApplicationSubscription[Any],
](
    ClosingContextManager,
    BoundedContext,
    WorksWithDecisions[TDecision],
):

    @abstractmethod
    def application_subscription(
        self,
        gt: int | None = None,
        topics: Sequence[str] = (),
    ) -> TApplicationSubscription:
        pass


class AggregatesApplicationSubscription[TDecision](
    AbstractApplicationSubscription[Streamed[TDecision]],
):
    """An iterator that yields all domain events recorded in an application
    sequence that have notification IDs greater than a given value. The iterator
    will block when all recorded domain events have been yielded, and then
    continue when new events are recorded. Domain events are returned along
    with tracking objects that identify the position in the application sequence.
    """

    def __init__(
        self,
        subscription: AbstractApplicationRecorderSubscription[
            AbstractApplicationRecorder
        ],
        mapper: AbstractMapper[Streamed[TDecision], TDecision, StoredEvent],
        context_name: str,
    ):
        """
        Starts a subscription to application's recorder.
        """
        self.subscription = subscription
        self.mapper = mapper
        self.context_name = context_name

    @override
    def __next__(
        self,
    ) -> tuple[Streamed[TDecision], TrackingInfo]:
        """Returns the next stored event from subscription to the application's
        recorder. Constructs a tracking object that identifies the position of
        the event in the application sequence. Constructs a domain event object
        from the stored event object using the application's mapper. Returns a
        tuple of the domain event object and the tracking object.
        """
        notification = next(self.subscription)
        tracking = TrackingInfo(self.context_name, notification.id)
        with null_metadata_in_context():
            domain_event = self.mapper.to_domain(notification)
        return domain_event, tracking

    @override
    def stop(self) -> None:
        """Stops the subscription to the application's recorder."""
        self.subscription.stop()


class GenericAggregatesApplication[
    TRecorder: AbstractProcessRecorder,
    TDecision,
](
    SupportsTranscoding[TDecision],
    SupportsApplicationSubscriptions[
        TDecision,
        AggregatesApplicationSubscription[TDecision],
    ],
):
    """Base class for event-sourced applications."""

    default_context_name = "Application"
    is_snapshotting_enabled: bool = False
    snapshotting_intervals: ClassVar[dict[type[Any], int]] = {}
    snapshotting_projectors: ClassVar[
        dict[
            type[Any],
            Projector[Any, Any],
        ]
    ] = {}
    log_section_size = 10

    AGGREGATE_CACHE_MAXSIZE = "AGGREGATE_CACHE_MAXSIZE"
    AGGREGATE_CACHE_FASTFORWARD = "AGGREGATE_CACHE_FASTFORWARD"
    AGGREGATE_CACHE_FASTFORWARD_SKIPPING = "AGGREGATE_CACHE_FASTFORWARD_SKIPPING"
    DEEPCOPY_FROM_AGGREGATE_CACHE = "DEEPCOPY_FROM_AGGREGATE_CACHE"

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # Set the 'is snapshotting enabled' environment variable.

    def __init__(self, *, env: EnvType | None = None, context_name: str | None = None):
        """Initialises an application with an
        :class:`~eventsourcing.persistence.InfrastructureFactory`,
        a :class:`~eventsourcing.persistence.Mapper`,
        an :class:`~eventsourcing.persistence.ApplicationRecorder`,
        an :class:`~eventsourcing.persistence.EventStore`,
        a :class:`~eventsourcing.application.Repository`, and
        a :class:`~eventsourcing.application.LocalNotificationLog`.
        """
        super().__init__(env=env, context_name=context_name)
        self.closing = Event()
        self.factory = self.construct_factory(self.environment)
        self.mapper = self.construct_mapper()
        self.recorder = self.construct_recorder()
        self.events = self.construct_event_store()
        self.snapshots: EventStore[TDecision] | None = None
        if (
            self.factory.is_snapshotting_enabled()
            or self.is_snapshotting_enabled
            or self.snapshotting_intervals
        ):
            self.snapshots = self.construct_snapshot_store()
        self._repository = self.construct_repository()
        self._notification_log = self.construct_notification_log()

    @property
    def repository(self) -> Repository[TDecision]:
        """An application's repository reconstructs aggregates from stored events."""
        return self._repository

    @property
    def notification_log(self) -> LocalNotificationLog:
        """An application's notification log presents all the aggregate events
        of an application in the order they were recorded as a sequence of event
        notifications.
        """
        return self._notification_log

    def construct_factory(
        self, environment: Environment
    ) -> InfrastructureFactory[AbstractTrackingRecorder]:
        """Constructs an :class:`~eventsourcing.persistence.InfrastructureFactory`
        for use by the application.
        """
        return InfrastructureFactory.construct(environment)

    def construct_mapper(self) -> StreamedDecisionMapper[TDecision]:
        """Constructs a :class:`~eventsourcing.persistence.Mapper`
        for use by the application.
        """
        transcoder = self.construct_transcoder()
        transcoder.check_decision_type(self)
        # self._check_decision_type(transcoder)
        return self.factory.mapper(transcoder=transcoder)

    @override
    def construct_transcoder(self) -> AbstractTranscoder[TDecision]:
        """Constructs a :class:`~eventsourcing.persistence.common.AbstractTranscoder`
        for use by the application.
        """
        return self.factory.transcoder()

    def construct_recorder(self) -> TRecorder:
        """Constructs an :class:`~eventsourcing.persistence.ApplicationRecorder`
        for use by the application.
        """
        return cast(TRecorder, self.factory.process_recorder())

    def construct_event_store(self) -> EventStore[TDecision]:
        """Constructs an :class:`~eventsourcing.persistence.EventStore`
        for use by the application to store and retrieve aggregate
        :class:`~eventsourcing.domain.Streamed` objects.
        """
        return self.factory.event_store(
            mapper=self.mapper,
            recorder=self.recorder,
        )

    def construct_snapshot_store(
        self,
    ) -> EventStore[TDecision]:
        """Constructs an :py:class:`~eventsourcing.persistence.EventStore`
        for use by the application to store and retrieve aggregate
        :class:`~eventsourcing.domain.Snapshot` objects.
        """
        recorder = self.factory.aggregate_recorder(purpose="snapshots")
        return self.factory.event_store(
            mapper=self.mapper,
            recorder=recorder,
        )

    def construct_repository(self) -> Repository[TDecision]:
        """Constructs a :py:class:`Repository` for use by the application."""
        cache_maxsize_envvar = self.environment.get(self.AGGREGATE_CACHE_MAXSIZE)
        cache_maxsize = int(cache_maxsize_envvar) if cache_maxsize_envvar else None
        return Repository[TDecision](
            event_store=self.events,
            snapshot_store=self.snapshots,
            cache_maxsize=cache_maxsize,
            fastforward=strtobool(
                self.environment.get(self.AGGREGATE_CACHE_FASTFORWARD, "y")
            ),
            fastforward_skipping=strtobool(
                self.environment.get(self.AGGREGATE_CACHE_FASTFORWARD_SKIPPING, "n")
            ),
            deepcopy_from_cache=strtobool(
                self.environment.get(self.DEEPCOPY_FROM_AGGREGATE_CACHE, "y")
            ),
        )

    def construct_notification_log(self) -> LocalNotificationLog:
        """Constructs a :class:`LocalNotificationLog` for use by the application."""
        return LocalNotificationLog(self.recorder, section_size=self.log_section_size)

    def save(
        self,
        *objs: CollectorProtocol[Streamed[TDecision]] | Streamed[TDecision] | None,
        processing_event: ProcessingEvent[TDecision] | None = None,
        **kwargs: Any,
    ) -> int | None:
        """Collects pending events from given aggregates and
        puts them in the application's event store.
        """
        for obj in objs:
            match obj:
                case None:
                    continue
                case Streamed(decision=decision):
                    self.check_decision_type(type(decision))
                case _:
                    self.check_decision_type(type(obj))
        processing_event = processing_event or ProcessingEvent[TDecision]()
        processing_event.collect_new_envelopes(*objs, **kwargs)
        notification_id = self._record(processing_event)
        self._take_snapshots(processing_event)
        self._notify(notification_id)
        return notification_id

    def _record(self, processing_event: ProcessingEvent[TDecision]) -> int | None:
        """Records given process event in the application's recorder."""
        notification_id = self.events.put(
            processing_event.events,
            tracking=processing_event.tracking,
            **processing_event.saved_kwargs,
        )
        if self.repository.cache and not self.repository.fastforward:
            for aggregate_id, aggregate in processing_event.aggregates.items():
                self.repository.cache.put(aggregate_id, aggregate)
        return notification_id

    def _take_snapshots(self, processing_event: ProcessingEvent[TDecision]) -> None:
        # Take snapshots using IDs and types.
        if self.snapshots and self.snapshotting_intervals:
            for event in processing_event.events:
                if isinstance(event, StreamedProtocol):
                    try:
                        aggregate = processing_event.aggregates[event.stream_id]
                    except KeyError:
                        continue
                    interval = self.snapshotting_intervals.get(type(aggregate))
                    if interval and event.stream_position % interval == 0:
                        try:
                            projector = self.snapshotting_projectors[type(aggregate)]
                        except KeyError:
                            if not isinstance(event, StreamedProtocol):
                                msg = (
                                    f"Cannot take snapshot for {type(aggregate)} with "
                                    "default project_aggregate() function, because its "
                                    f"domain event {type(event)} does not implement "
                                    "the 'can mutate' protocol (see CanMutateProtocol)."
                                    f" Please define application class {type(self)}"
                                    " with class variable 'snapshotting_projectors', "
                                    f"to be a dict that has {type(aggregate)} as a key "
                                    "with the aggregate projector function for "
                                    f"{type(aggregate)} as the value for that key."
                                )
                                raise ProgrammingError(msg) from None

                            projector = evolve_aggregate
                        self.take_snapshot(
                            aggregate_id=event.stream_id,
                            aggregate_cls=aggregate.__class__,
                            version=event.stream_position,
                            projector=projector,
                        )

    def take_snapshot[T: MutableAggregateProtocol[Any]](
        self,
        aggregate_id: str,
        aggregate_cls: type[T] | None = None,
        *,
        version: int | None = None,
        projector: Projector[Any, Any] = evolve_aggregate,
    ) -> None:
        """Takes a snapshot of the recorded state of the aggregate,
        and puts the snapshot in the snapshot store.
        """
        if self.snapshots is None:
            msg = (
                "Can't take snapshot without snapshots store. Please "
                "set environment variable IS_SNAPSHOTTING_ENABLED to "
                "a true value (e.g. 'y'), or set 'is_snapshotting_enabled' "
                "on application class, or set 'snapshotting_intervals' on "
                "application class."
            )
            raise AssertionError(msg)
        aggregate = self.repository.get(
            aggregate_id, aggregate_cls, version=version, projector=projector
        )
        snapshot_class = getattr(type(aggregate), "Snapshot", None)
        if snapshot_class is None:
            msg = (
                "Aggregate does not have a snapshot class. "
                f"Please define a nested 'Snapshot' class on {type(aggregate)}."
            )
            raise AssertionError(msg)
        if not isinstance(snapshot_class, SnapshotProtocol):
            msg = (
                f"Snapshot class {snapshot_class} does not"
                f"implement the snapshot protocol"
            )
            raise TypeError(msg)

        snapshot = snapshot_class.take(aggregate)

        self.snapshots.put([snapshot])

    def _notify(self, notification_id: int | None) -> None:
        """Called after new aggregate events have been saved. This
        method on this class doesn't actually do anything,
        but this method may be implemented by subclasses that
        need to take action when new domain events have been saved.
        """

    @override
    def application_subscription(
        self,
        gt: int | None = None,
        topics: Sequence[str] = (),
    ) -> AggregatesApplicationSubscription[TDecision]:
        return AggregatesApplicationSubscription[TDecision](
            subscription=self.recorder.subscribe(gt=gt, topics=topics),
            mapper=self.mapper,
            context_name=self.environment.name,
        )

    @override
    def close(self) -> None:
        with contextlib.suppress(AttributeError):
            self.closing.set()
            self.factory.close()


class AggregateNotFoundError(EventSourcingError):
    """Raised when an :class:`~eventsourcing.domain.GenericAggregate`
    object is not found in a :class:`Repository`.
    """


class DcbApplicationSubscription[
    TRecorder: AbstractDcbRecorder,
    TDecision,
](AbstractApplicationSubscription[Tagged[TDecision]]):
    """An iterator that yields all events recorded in an application
    sequence that have sequence numbers greater than a given value. The iterator
    will block when all events have been yielded, and then
    continue when new ones are recorded. Events are returned along
    with tracking objects that identify the position in the application sequence.
    """

    def __init__(
        self,
        subscription: AbstractDcbSubscription[TRecorder],
        mapper: TaggedDecisionMapper[TDecision],
        context_name: str,
    ):
        """
        Starts a subscription to application's recorder.
        """
        self.subscription = subscription
        self.mapper = mapper
        self.context_name = context_name

    @override
    def __next__(
        self,
    ) -> tuple[Tagged[TDecision], TrackingInfo]:
        """Returns the next stored event from subscription to the application's
        recorder. Constructs a tracking object that identifies the position of
        the event in the application sequence. Constructs a domain event object
        from the stored event object using the application's mapper. Returns a
        tuple of the domain event object and the tracking object.
        """
        sequenced = next(self.subscription)
        tracking = TrackingInfo(self.context_name, sequenced.position)
        with null_metadata_in_context():
            try:
                event = self.mapper.to_domain(sequenced.event)
            except Exception as e:
                msg = (
                    f"Failed to deserialise sequenced event"
                    f" at position {sequenced.position}"
                )
                raise MapperDeserialisationError(msg) from e
        return event, tracking

    @override
    def stop(self) -> None:
        """Stops the subscription to the application's recorder."""
        self.subscription.stop()


class BasicDcbApplication(
    ClosingContextManager,
    BoundedContext,
):
    recorder: AbstractDcbRecorder

    def __init__(self, *, env: EnvType | None = None, context_name: str | None = None):
        super().__init__(env=env, context_name=context_name)
        self.factory = DcbInfrastructureFactory.construct(self.environment)
        self.recorder = self.factory.dcb_recorder()

    @override
    def close(self) -> None:
        with contextlib.suppress(AttributeError):
            self.factory.close()


class GenericDcbApplication[TDecision](
    BasicDcbApplication,
    SupportsTranscoding[TDecision],
    SupportsApplicationSubscriptions[
        TDecision,
        DcbApplicationSubscription[AbstractDcbRecorder, TDecision],
    ],
):
    def __init__(self, *, env: EnvType | None = None, context_name: str | None = None):
        super().__init__(env=env, context_name=context_name)
        transcoder = self.construct_transcoder()
        self.mapper = TaggedDecisionMapper[TDecision](
            transcoder=transcoder,
            compressor=self.factory.compressor(),
            cipher=self.factory.cipher(),
        )
        self.events = DcbEventStore[TDecision](self.mapper, self.recorder)
        self.repository = DcbRepository[TDecision](self.events)

    @overload
    def do(self, s: GenericCommandSlice[Any]) -> int:
        """
        Overload for command slaces, which returns the sequence position
        of the last newly recorded event generated by the command.
        """

    @overload
    def do[TSlice: GenericQuerySlice[Any]](self, s: TSlice) -> TSlice:
        """
        Overload for query slaces, which returns the slice itself.
        """

    def do[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]](
        self, s: TSlice
    ) -> TSlice | int:
        """
        For commands: advances and executes slice, saves events, returns
        sequence position. For queries: Advances and return slice.
        """
        if isinstance(s, GenericCommandSlice):
            self.repository.advance(s).execute()
            return self.repository.save(s)
        assert isinstance(s, GenericQuerySlice)
        return self.repository.advance(s)

    @override
    def application_subscription(
        self,
        gt: int | None = None,
        topics: Sequence[str] = (),
    ) -> DcbApplicationSubscription[AbstractDcbRecorder, TDecision]:
        return DcbApplicationSubscription(
            subscription=self.recorder.subscribe(
                query=DcbQuery(items=[DcbQueryItem(types=list(topics))]),
                after=gt,
            ),
            mapper=self.mapper,
            context_name=self.environment.name,
        )


class DcbRepository[TDecision]:
    def __init__(self, eventstore: DcbEventStore[TDecision]):
        self.eventstore = eventstore

    def save(
        self,
        p: GenericPerspective[TDecision] | None,
        tracking: TrackingInfo | None = None,
    ) -> int:
        return self.eventstore.append(
            events=() if p is None else p.collect_new_envelopes(),
            cb=None if p is None else p.consistency_boundary(),
            after=None if p is None else p.last_known_position,
            tracking=tracking,
        )

    def get[TState: GenericEnduringObject[Any]](
        self, enduring_object_id: str, enduring_object_cls: type[TState]
    ) -> TState:
        cb = [Selector(tags=[enduring_object_id])]
        events = self.eventstore.read(*cb)
        new_obj: TState = enduring_object_cls.__new__(enduring_object_cls)
        new_obj.id = enduring_object_id
        count_events = 0
        obj: TState | None = new_obj
        for event in events:
            assert isinstance(event, MutatorProtocol)
            count_events += 1
            obj = event.mutate(obj)
        if count_events == 0 or obj is None:
            raise NotFoundError
        obj.last_known_position = events.head
        return obj

    def get_many(
        self,
        ids: Sequence[str],
        *,
        classes: Sequence[type[GenericEnduringObject[TDecision]]] = (),
        cls: type[GenericEnduringObject[TDecision]] | None = None,
    ) -> list[GenericEnduringObject[TDecision] | None]:
        if len(classes) == 0:
            assert cls is not None
            classes = [cls] * len(ids)
        cb = [Selector(tags=[id_]) for id_ in ids]
        objs: dict[str, GenericEnduringObject[TDecision] | None] = {}
        for obj_id, obj_cls in zip(ids, classes, strict=True):
            new_obj = obj_cls.__new__(obj_cls)
            new_obj.id = obj_id
            objs[obj_id] = new_obj
        event_counts: dict[str, int] = defaultdict(int)
        read_response = self.eventstore.read(cb)
        for event in read_response:
            assert isinstance(event, MutatorProtocol)
            for tag in event.tags:
                event_counts[tag] += 1
                obj = objs.get(tag)
                if obj is not None:
                    objs[tag] = event.mutate(obj)
        for id_ in ids:
            obj = objs.get(id_)
            if event_counts[id_] == 0 or obj is None:
                objs[id_] = None
            else:
                obj.last_known_position = read_response.head
        return list(objs.values())

    def get_group[TState: GenericGroup[Any]](
        self, cls: type[TState], *enduring_object_ids: str
    ) -> TState:
        enduring_objects = self.get_many(
            ids=enduring_object_ids,
            classes=cls.classes,
        )
        group = cls(*enduring_objects)
        last_known_positions = [
            o.last_known_position
            for o in enduring_objects
            if o and o.last_known_position
        ]
        group.last_known_position = (
            max(last_known_positions) if last_known_positions else None
        )
        return group

    def advance[TState: GenericPerspective[Any]](self, p: TState) -> TState:
        read_response = self.eventstore.read(
            cb=p.consistency_boundary(),
            after=p.last_known_position,
        )
        for event in read_response:
            assert isinstance(event, MutatorProtocol)
            event.mutate(p)
        p.last_known_position = read_response.head
        return p
