from __future__ import annotations

import contextlib
from abc import ABC, abstractmethod
from collections import defaultdict
from collections.abc import Callable, Iterator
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
from eventsourcing.decider import Decider, DecisionResult, ProjectedState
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
    mark_slice_executed,
)
from eventsourcing.errors import (
    IntegrityError,
    MapperDeserialisationError,
    NotFoundError,
    ProgrammingError,
)
from eventsourcing.metadata import clear_metadata, set_metadata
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
    TaggedDecisionMapper,
)
from eventsourcing.persistence.streams import (
    AbstractApplicationRecorder,
    AbstractApplicationRecorderSubscription,
    AbstractProcessRecorder,
    Notification,
    StreamedDecisionMapper,
    StreamEvent,
    StreamsEventStore,
    StreamsInfrastructureFactory,
)
from eventsourcing.types import (
    CollectorProtocol,
    EnvelopeProtocol,
    EvolverFunc,
    ImmutableAggregateProtocol,
    InitialStateFunc,
    MutableAggregateProtocol,
    MutatorProtocol,
    ProjectorFunc,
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
    """Unbounded in-memory key-value cache for reconstructed aggregates."""

    def __init__(self) -> None:
        self.cache: dict[KT, Any] = {}

    def get(self, key: KT, *, evict: bool = False) -> VT:
        """
        Returns the cached value for ``key``
        (optionally evicting it), or raises `KeyError`.
        """
        if evict:
            return self.cache.pop(key)
        return self.cache[key]

    def put(self, key: KT, value: VT | None) -> None:
        """Stores ``value`` under ``key``."""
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
        """Removes all entries from the cache."""
        self.root[:] = [
            self.root,
            self.root,
            None,
            None,
        ]  # initialize by pointing to self

    @override
    def get(self, key: KT, *, evict: bool = False) -> VT:
        """
        Returns the cached value for ``key`` and marks
        it as most-recently used (or evicts it).
        """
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
        """
        Inserts or updates ``key``, evicting and returning
        the least-recently used entry if full.
        """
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
    """
    Reconstructs stream-based aggregates from events in a
    `~eventsourcing.persistence.streams.StreamsEventStore`, optionally consulting a
    snapshot store and an in-memory cache.
    """

    FASTFORWARD_LOCKS_CACHE_MAXSIZE = 50

    def __init__(
        self,
        event_store: StreamsEventStore[TDecision],
        *,
        snapshot_store: StreamsEventStore[TDecision] | None = None,
        cache_maxsize: int | None = None,
        fastforward: bool = True,
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ):
        """
        Initialises the repository with an ``event_store`` and optional
        ``snapshot_store``, LRU ``cache_maxsize``, fast-forward controls, and
        ``deepcopy_from_cache`` protection.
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
    ) -> TState: ...

    # OVERLOAD 1: No projector provided.
    # TState is STRICTLY BOUND to MutableAggregateProtocol.

    @overload
    def get[TState](
        self,
        aggregate_id: str,
        *,
        version: int | None = None,
        projector: ProjectorFunc[TState, Streamed[TDecision]],
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ) -> TState: ...

    # OVERLOAD 2: Custom projector provided (no class).
    # TState is UNBOUND (can be immutable, read model, etc.).

    @overload
    def get[TState](
        self,
        aggregate_id: str,
        aggregate_cls: type[TState] | None,
        *,
        version: int | None = None,
        projector: ProjectorFunc[TState, Streamed[TDecision]],
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ) -> TState: ...

    # OVERLOAD 3: Both provided.
    # TState is UNBOUND.

    def get[TState](
        self,
        aggregate_id: str,
        aggregate_cls: type[TState] | None = None,
        *,
        version: int | None = None,
        projector: ProjectorFunc[TState, Streamed[TDecision]] | None = None,
        fastforward_skipping: bool = False,
        deepcopy_from_cache: bool = True,
    ) -> TState:
        """
        Reconstructs and returns the aggregate or projected state for
        ``aggregate_id`` (optionally up to ``version``), raising
        `~eventsourcing.errors.NotFoundError` if no events exist.
        """
        # Need to know what type of thing we are dealing with, either from
        # the `aggregate_cls` or from a custom projector function.
        if aggregate_cls is None and projector is None:  # pragma: no cover
            msg = (
                "Please supply either a mutable aggregate "
                "class or a projector function for the aggregate"
            )
            raise ProgrammingError(msg)

        if projector is None:
            # Safely cast evolve_aggregate to match the unbounded TState signature.
            # This is perfectly safe at runtime because Overload 1 guarantees that
            # if we get to this block, TState IS actually a MutableAggregateProtocol.
            projector = cast(
                ProjectorFunc[TState, Streamed[TDecision]], evolve_aggregate
            )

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
                                    raise NotFoundError(aggregate_id)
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
        projector: ProjectorFunc[TState, Streamed[TDecision]],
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
            raise NotFoundError(msg)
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
    :class:`~eventsourcing.persistence.streams.Notification` objects.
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
        :class:`~eventsourcing.persistence.streams.Notification` objects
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
        :class:`~eventsourcing.persistence.streams.Notification` objects
        from the notification log.
        """


class LocalNotificationLog(NotificationLog):
    """Notification log that presents sections of event notifications retrieved from an
    :class:`~eventsourcing.persistence.streams.AbstractApplicationRecorder`.
    """

    DEFAULT_SECTION_SIZE = 10

    def __init__(
        self,
        recorder: AbstractApplicationRecorder,
        section_size: int = DEFAULT_SECTION_SIZE,
    ):
        """Initialises a local notification object with given
        :class:`~eventsourcing.persistence.streams.AbstractApplicationRecorder`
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
        :class:`~eventsourcing.persistence.streams.Notification` objects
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
        """
        Formats ``first_id`` and ``last_id`` as a ``"first,last"`` section ID string.
        """
        return f"{first_id},{last_id}"


class ProcessingEvent[TDecision]:
    """
    Bundles an upstream `~eventsourcing.persistence.common.TrackingInfo` with the
    downstream domain events produced while processing that notification, so both
    can be recorded atomically in a single transaction.
    """

    def __init__(self, tracking: TrackingInfo | None = None):
        """Initialises a processing event with optional upstream ``tracking`` info."""
        self.tracking = tracking
        self.events = list[Streamed[TDecision]]()
        self.aggregates = dict[str, MutableAggregateProtocol[StreamedProtocol[Any]]]()
        self.saved_kwargs: dict[Any, Any] = {}

    def save(
        self,
        *objs: CollectorProtocol[Streamed[TDecision]] | Streamed[TDecision] | None,
        **kwargs: Any,
    ) -> None:
        """
        Collects pending `~eventsourcing.domain.Streamed`
        events from the given aggregates or envelopes.
        """
        for obj in objs:
            if obj is None:
                continue
            if isinstance(obj, EnvelopeProtocol):
                self.events.append(obj)
            else:
                if isinstance(obj, CollectorProtocol):
                    for event in obj.collect_triggered_events():
                        self.events.append(event)
                if isinstance(obj, MutableAggregateProtocol):
                    self.aggregates[obj.id] = obj

        self.saved_kwargs.update(kwargs)


class AbstractApplicationSubscription[TEnvelope: EnvelopeProtocol[Any]](
    Iterator[tuple[TEnvelope, TrackingInfo]],
    ABC,
):
    """
    Context-managed iterator yielding ``(envelope, tracking_info)`` pairs from an
    application's event sequence, blocking for new events after catching up.
    """

    @override
    def __iter__(self) -> Self:
        return self

    @abstractmethod
    @override
    def __next__(self) -> tuple[TEnvelope, TrackingInfo]:
        """Returns the next ``(envelope, tracking_info)`` pair from the subscription."""

    @abstractmethod
    def stop(self) -> None:
        """Stops the underlying recorder subscription and unblocks iteration."""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object, **kwargs: Any) -> None:
        self.stop()

    def __del__(self) -> None:
        """Stops the stored event subscription."""
        with contextlib.suppress(AttributeError):
            self.stop()


class BoundedContext(ClosingContextManager):
    """
    Base context-managed class for bounded-context applications, resolving runtime
    configuration into a named `~eventsourcing.common.Environment`.
    """

    default_context_name: ClassVar[str]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        if "default_context_name" not in cls.__dict__:
            cls.default_context_name = cls.__name__
        if "env" in cls.__dict__:  # pragma: no cover
            msg = f"Setting 'env' on {cls} is deprecated"
            raise ProgrammingError(msg)

    def __init__(self, *, env: EnvType | None = None, context_name: str | None = None):
        """
        Initialises the bounded context with optional
        ``env`` overrides and ``context_name``.
        """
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
    """
    Abstract mixin for applications that construct a decision transcoder.
    """

    @abstractmethod
    def construct_transcoder(self) -> AbstractTranscoder[TDecision]:
        """
        Constructs and returns the
        `~eventsourcing.persistence.common.AbstractTranscoder`
        for this application.
        """


class SupportsApplicationSubscriptions[
    TDecision,
    TApplicationSubscription: AbstractApplicationSubscription[Any],
](
    BoundedContext,
    WorksWithDecisions[TDecision],
):
    """
    Abstract base class for bounded contexts that expose a live event subscription.
    """

    @abstractmethod
    def subscribe(
        self,
        after: int | None = None,
        topics: Sequence[str] = (),
    ) -> TApplicationSubscription:
        """
        Returns a blocking subscription yielding events after
        ``after``, optionally filtered by ``topics``.
        """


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
        mapper: AbstractMapper[Streamed[TDecision], TDecision, StreamEvent],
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
        with clear_metadata():
            domain_event = self.mapper.to_domain(notification)
        return domain_event, tracking

    @override
    def stop(self) -> None:
        """Stops the subscription to the application's recorder."""
        self.subscription.stop()


class GenericAggregatesApplication[TDecision](
    SupportsTranscoding[TDecision],
    SupportsApplicationSubscriptions[
        TDecision,
        AggregatesApplicationSubscription[TDecision],
    ],
):
    """
    Base class for stream-based event-sourced applications.

    Non-generic base classes are provided by
    `eventsourcing.pydantic.AggregatesApplication`,
    `eventsourcing.msgspec.AggregatesApplication`,
    and `eventsourcing.dataclasses.AggregatesApplication`.
    """

    default_context_name = "Application"
    is_snapshotting_enabled: bool = False
    snapshotting_intervals: ClassVar[dict[type[Any], int]] = {}
    snapshotting_projectors: ClassVar[
        dict[
            type[Any],
            ProjectorFunc[Any, Any],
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
        """
        Initialises the application with a
        `~eventsourcing.persistence.streams.StreamsInfrastructureFactory`,
        `~eventsourcing.persistence.streams.StreamedDecisionMapper`,
        `~eventsourcing.persistence.streams.AbstractProcessRecorder`,
        `~eventsourcing.persistence.streams.StreamsEventStore`,
        `Repository`, and `LocalNotificationLog`.
        """
        super().__init__(env=env, context_name=context_name)
        self.closing = Event()
        self.factory = self.construct_factory(self.environment)
        self.mapper = self.construct_mapper()
        self.recorder = self.construct_recorder()
        self.events = self.construct_event_store()
        self.snapshots: StreamsEventStore[TDecision] | None = None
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
    ) -> StreamsInfrastructureFactory[AbstractTrackingRecorder]:
        """
        Constructs a `~eventsourcing.persistence.streams.StreamsInfrastructureFactory`
        for use by the application.
        """
        return StreamsInfrastructureFactory.construct(environment)

    def construct_mapper(self) -> StreamedDecisionMapper[TDecision]:
        """
        Constructs a `~eventsourcing.persistence.streams.StreamedDecisionMapper` for use
        by the application.
        """
        transcoder = self.construct_transcoder()
        transcoder.check_decision_type(self)
        # self._check_decision_type(transcoder)
        return self.factory.mapper(transcoder=transcoder)

    def construct_recorder(self) -> AbstractProcessRecorder:
        """
        Constructs an `~eventsourcing.persistence.streams.AbstractProcessRecorder`
        for use by the application.
        """
        return self.factory.process_recorder()

    def construct_event_store(self) -> StreamsEventStore[TDecision]:
        """
        Constructs a `~eventsourcing.persistence.streams.StreamsEventStore` to store
        and retrieve `~eventsourcing.domain.Streamed` aggregate events.
        """
        return self.factory.event_store(
            mapper=self.mapper,
            recorder=self.recorder,
        )

    def construct_snapshot_store(
        self,
    ) -> StreamsEventStore[TDecision]:
        """
        Constructs a `~eventsourcing.persistence.streams.StreamsEventStore` to store
        and retrieve `~eventsourcing.domain.Streamed` aggregate snapshot envelopes.
        """
        recorder = self.factory.aggregate_recorder(purpose="snapshots")
        return self.factory.event_store(
            mapper=self.mapper,
            recorder=recorder,
        )

    def construct_repository(self) -> Repository[TDecision]:
        """Constructs a `Repository` for use by the application."""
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
        """
        Constructs a `LocalNotificationLog` for use by the application.
        """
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
        processing_event.save(*objs, **kwargs)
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
                    except KeyError:  # pragma: no cover
                        continue
                    interval = self.snapshotting_intervals.get(type(aggregate))
                    if interval and event.stream_position % interval == 0:
                        try:
                            projector = self.snapshotting_projectors[type(aggregate)]
                        except KeyError:
                            if not isinstance(
                                event, StreamedProtocol
                            ):  # pragma: no cover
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
                else:  # pragma: no cover
                    pass

    def take_snapshot[T: MutableAggregateProtocol[Any] | ImmutableAggregateProtocol](
        self,
        aggregate_id: str,
        aggregate_cls: type[T] | None = None,
        *,
        version: int | None = None,
        projector: ProjectorFunc[Any, Any] = evolve_aggregate,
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
        if not isinstance(snapshot_class, SnapshotProtocol):  # pragma: no cover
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
    def subscribe(
        self,
        after: int | None = None,
        topics: Sequence[str] = (),
    ) -> AggregatesApplicationSubscription[TDecision]:
        """
        Subscribes to the application's recorder after notification ID ``after``
        (optionally filtered by ``topics``) and returns an
        `AggregatesApplicationSubscription`.
        """
        return AggregatesApplicationSubscription[TDecision](
            subscription=self.recorder.subscribe(after=after, topics=topics),
            mapper=self.mapper,
            context_name=self.environment.name,
        )

    @override
    def close(self) -> None:
        """
        Closes the application's infrastructure factory and releases database resources.
        """
        with contextlib.suppress(AttributeError):
            self.closing.set()
            self.factory.close()


class DcbApplicationSubscription[TDecision](
    AbstractApplicationSubscription[Tagged[TDecision]]
):
    """An iterator that yields all events recorded in an application
    sequence that have sequence numbers greater than a given value. The iterator
    will block when all events have been yielded, and then
    continue when new ones are recorded. Events are returned along
    with tracking objects that identify the position in the application sequence.
    """

    def __init__(
        self,
        subscription: AbstractDcbSubscription[AbstractDcbRecorder],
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
        with clear_metadata():
            try:
                event = self.mapper.to_domain(sequenced.event)
            except Exception as e:  # pragma: no cover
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


class BasicDcbApplication(BoundedContext):
    """
    Minimal DCB bounded context configuring a `recorder` without
    opinionated transcoding or repository layers.
    """

    recorder: AbstractDcbRecorder

    def __init__(self, *, env: EnvType | None = None, context_name: str | None = None):
        """
        Initialises the DCB infrastructure `factory` and `recorder` from ``env`` and
        ``context_name``.
        """
        super().__init__(env=env, context_name=context_name)
        self.factory = DcbInfrastructureFactory.construct(self.environment)
        self.recorder = self.factory.dcb_recorder()

    @override
    def close(self) -> None:
        """
        Closes the DCB infrastructure factory and releases underlying connections.
        """
        with contextlib.suppress(AttributeError):
            self.factory.close()


class GenericDcbApplication[TDecision](
    BasicDcbApplication,
    SupportsTranscoding[TDecision],
    SupportsApplicationSubscriptions[
        TDecision,
        DcbApplicationSubscription[TDecision],
    ],
):
    """
    Full-featured Dynamic Consistency Boundaries (DCB) application providing a
    transcoder-backed `events` store, `repository`, slice executor (:meth:`do`),
    perspective save method (:meth:`save`), a command method for deciders
    (:meth:`decide`), and live subscriptions (:meth:`subscribe`).

    Non-generic base classes are provided by
    `eventsourcing.pydantic.DcbApplication`,
    `eventsourcing.msgspec.DcbApplication`,
    and `eventsourcing.dataclasses.DcbApplication`.

    """

    repository: DcbRepository[TDecision]
    events: DcbEventStore[TDecision]
    mapper: TaggedDecisionMapper[TDecision]

    def __init__(self, *, env: EnvType | None = None, context_name: str | None = None):
        """
        Initialises `mapper`, `events`, and `repository`
        on top of `BasicDcbApplication`.
        """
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
    def do(self, s: GenericCommandSlice[TDecision]) -> int:
        """
        Overload for command slices, which returns the sequence position
        of the last newly recorded event generated by the command.
        """

    @overload
    def do[TSlice: GenericQuerySlice[Any]](self, s: TSlice) -> TSlice:
        """
        Overload for query slices, which returns the slice itself.
        """

    def do[TSlice: GenericQuerySlice[Any] | GenericCommandSlice[Any]](
        self, s: TSlice
    ) -> TSlice | int:
        """
        Executes a single-use DCB vertical slice against the event store.

        For a `~eventsourcing.domain.GenericCommandSlice`, advances the slice across
        matching historical events, calls
        `~eventsourcing.domain.GenericCommandSlice.execute`,
        atomically appends triggered events subject to its consistency boundary, and
        returns the resulting sequence position. For a
        `~eventsourcing.domain.GenericQuerySlice`, advances and returns the projected
        slice. Raises `~eventsourcing.errors.ProgrammingError` if the slice instance
        has already been executed.
        """
        mark_slice_executed(s)
        self.check_decision_type(s.works_with_decision_type)
        if isinstance(s, GenericCommandSlice):
            self.repository.advance(s).execute()
            return self.save(s)
        assert isinstance(s, GenericQuerySlice)
        return self.repository.advance(s)

    def save(
        self,
        perspective: GenericPerspective[TDecision] | None,
        tracking: TrackingInfo | None = None,
    ) -> int:
        """
        Collects pending `~eventsourcing.domain.Tagged` events from ``perspective``
        and appends them to the event store conditional on
        `~eventsourcing.domain.GenericPerspective.consistency_boundary` and
        `~eventsourcing.domain.GenericPerspective.last_known_position` (along with
        optional ``tracking`` info), returning the new sequence position.
        """
        return self.repository.save(perspective, tracking)

    def decide[TCommand, TState, TEvent](
        self,
        decider: Decider[TCommand, TState, TEvent],
        command: TCommand,
        *,
        cb: Selector | Sequence[Selector],
        tags: Sequence[str] | Callable[[TEvent], Sequence[str]],
        expected_position: int | None = None,
        tracking: TrackingInfo | None = None,
    ) -> DecisionResult[TState, TEvent]:
        """
        Projects state across ``cb`` using ``decider``, invokes ``decider.decide``
        with ``command``, atomically appends any emitted decisions tagged with
        ``tags``, and returns a `~eventsourcing.decider.DecisionResult`.

        If ``expected_position`` is given, raises
        `~eventsourcing.errors.IntegrityError` before invoking ``decider.decide``
        whenever ``cb`` has advanced past ``expected_position`` or
        ``expected_position`` exceeds the current read head. When no new decisions
        are emitted and ``tracking`` is `None`, skips persistence and returns the
        current projected state and read head.
        """
        projected = self.repository.project(
            cb,
            initial_state=decider.initial_state,
            evolve=decider.evolve,
        )
        if expected_position is not None and (
            expected_position > (projected.head or 0)
            or (projected.max_seen_position or 0) > expected_position
        ):
            msg = (
                f"Expected position {expected_position}, "
                f"but boundary moved to {projected.max_seen_position} "
                f"(head={projected.head})"
            )
            raise IntegrityError(msg)

        new_decisions = tuple(decider.decide(command, projected.state))
        if not new_decisions and tracking is None:
            return DecisionResult(
                position=projected.head,
                state=projected.state,
                events=(),
            )

        state = projected.state
        envelopes: list[Tagged[TEvent]] = []
        for decision in new_decisions:
            self.check_decision_type(type(decision))
            event_tags = list(tags(decision) if callable(tags) else tags)
            envelopes.append(Tagged(decision=decision, tags=event_tags))
            state = decider.evolve(state, decision)

        position = self.events.append(
            cast(list[Tagged[Any]], envelopes),
            cb=cb,
            after=projected.head,
            tracking=tracking,
        )
        return DecisionResult(
            position=position or projected.head,
            state=state,
            events=new_decisions,
        )

    @override
    def subscribe(
        self,
        after: int | None = None,
        topics: Sequence[str] = (),
    ) -> DcbApplicationSubscription[TDecision]:
        """
        Subscribes to the DCB recorder after sequence position ``after`` (optionally
        filtered by ``topics``) and returns a `DcbApplicationSubscription`.
        """
        return DcbApplicationSubscription(
            subscription=self.recorder.subscribe(
                query=(
                    DcbQuery(items=[DcbQueryItem(types=list(topics))])
                    if topics
                    else DcbQuery()
                ),
                after=after,
            ),
            mapper=self.mapper,
            context_name=self.environment.name,
        )


class DcbRepository[TDecision](WorksWithDecisions[TDecision]):
    """
    Repository for saving, reconstructing, and advancing DCB perspectives
    (`~eventsourcing.domain.GenericEnduringObject`,
    `~eventsourcing.domain.GenericGroup`, and slices) over a
    `~eventsourcing.persistence.dcb.DcbEventStore`.
    """

    def __init__(self, event_store: DcbEventStore[TDecision]):
        """Initialises the DCB repository backed by ``event_store``."""
        self.event_store = event_store

    def save(
        self,
        perspective: GenericPerspective[TDecision] | None,
        tracking: TrackingInfo | None = None,
    ) -> int:
        """
        Collects pending `~eventsourcing.domain.Tagged` events from ``p`` and appends
        them to the event store conditional on
        `~eventsourcing.domain.GenericPerspective.consistency_boundary` and
        `~eventsourcing.domain.GenericPerspective.last_known_position` (along with
        optional ``tracking`` info), returning the new sequence position.
        """
        events = () if perspective is None else perspective.collect_triggered_events()
        cb = None if perspective is None else perspective.consistency_boundary()
        after = None if perspective is None else perspective.last_known_position
        position = self.event_store.append(
            events=events,
            cb=cb,
            after=after,
            tracking=tracking,
        )
        if perspective is not None and position is not None:
            perspective.last_known_position = position
        return position

    def get[TState: GenericEnduringObject[Any]](
        self, enduring_object_id: str, enduring_object_cls: type[TState]
    ) -> TState:
        """
        Reconstructs the enduring object of type ``enduring_object_cls`` identified
        by ``enduring_object_id``, or raises `~eventsourcing.errors.NotFoundError` if
        no events exist for that ID.
        """
        cb = [Selector(tags=[enduring_object_id])]
        events = self.event_store.read(*cb)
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
        """
        Reconstructs multiple enduring objects for ``ids`` in a single DCB query,
        returning a `list` aligned with ``ids`` where missing objects are `None`.
        """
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
        read_response = self.event_store.read(cb)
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
        """
        Reconstructs a `~eventsourcing.domain.GenericGroup` of type ``cls`` along
        with its member enduring objects for ``enduring_object_ids`` in a single DCB
        read, preserving their shared
        `~eventsourcing.domain.GenericPerspective.last_known_position`.
        """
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
        """
        Reads any events matching ``p.consistency_boundary()`` recorded after
        ``p.last_known_position``, mutates ``p``, updates ``p.last_known_position``
        to the read head, and returns ``p``.
        """
        read_response = self.event_store.read(
            cb=p.consistency_boundary(),
            after=p.last_known_position,
        )
        for event in read_response:
            assert isinstance(event, MutatorProtocol)
            event.mutate(p)
        p.last_known_position = read_response.head
        return p

    def project[TState, TEvent](
        self,
        cb: Selector | Sequence[Selector] | None,
        *,
        initial_state: InitialStateFunc[TState],
        evolve: EvolverFunc[TState, TEvent],
    ) -> ProjectedState[TState]:
        """
        Reads all events matching ``cb``, folds their decisions from
        ``initial_state()`` using ``evolve()`` (with each envelope's metadata bound
        into the local metadata context), and returns a
        `~eventsourcing.decider.ProjectedState`.
        """
        response = self.event_store.read(cb)
        state = initial_state()
        count = 0
        for envelope in response:
            with set_metadata(envelope.metadata, replace=True):
                state = evolve(state, cast(TEvent, envelope.decision))
            count += 1
        return ProjectedState(
            state=state,
            head=response.head,
            max_seen_position=response.max_seen_position,
            count=count,
        )
