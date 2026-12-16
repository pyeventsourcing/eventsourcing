from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Self, override

from eventsourcing.common import WorksWithDecisions
from eventsourcing.domain import Selector, Tagged
from eventsourcing.errors import (
    CancelledByUserError,
    MapperDeserialisationError,
    ProgrammingError,
)
from eventsourcing.metadata import clear_metadata
from eventsourcing.persistence.common import (
    AbstractMapper,
    AbstractTrackingRecorder,
    BaseInfrastructureFactory,
    Queue,
    ShutDown,
)
from eventsourcing.utils import get_topic, resolve_topic

if TYPE_CHECKING:
    from uuid import UUID

    from eventsourcing.common import Environment
    from eventsourcing.persistence.common import (
        AbstractCipher,
        AbstractCompressor,
        AbstractTranscoder,
        TrackingInfo,
    )


@dataclass(frozen=True)
class DcbQueryItem:
    """Single selection criterion within a :class:`DcbQuery`.

    An event matches if its ``type`` is in ``types`` (or ``types`` is empty)
    AND all tags in ``tags`` are present in the event's ``tags``.
    """

    types: Sequence[str] = field(default_factory=tuple)
    tags: Sequence[str] = field(default_factory=tuple)


@dataclass(frozen=True)
class DcbQuery:
    """Filter selecting events across an event store.

    An event matches if it satisfies at least one item in ``items``,
    or if ``items`` is empty.
    """

    items: Sequence[DcbQueryItem] = field(default_factory=tuple)


@dataclass(frozen=True)
class DcbAppendCondition:
    """Optimistic concurrency guard for :meth:`AbstractDcbRecorder.append`.

    Causes :meth:`~AbstractDcbRecorder.append` to raise
    :class:`~eventsourcing.errors.IntegrityError` if any event recorded
    strictly after ``after`` (or from the beginning if ``after`` is `None`)
    matches ``fail_if_events_match``.
    """

    fail_if_events_match: DcbQuery = field(default_factory=DcbQuery)
    after: int | None = None


@dataclass(kw_only=True, frozen=True)
class DcbEvent:
    """
    Serialised `Decision <eventsourcing.domain.AbstractDecision>`
    appended or read from a `AbstractDcbRecorder`.
    """

    type: str
    """Event type name used for filtering and deserialisation."""

    data: bytes
    """Serialised event payload."""

    tags: Sequence[str] = field(default_factory=tuple)
    """Consistency boundary tags associated with the event."""

    event_id: UUID
    """Unique identifier for the domain event."""

    metadata: dict[str, str] = field(default_factory=dict)
    """Arbitrary key-value metadata stored alongside the event."""


@dataclass(frozen=True)
class DcbSequencedEvent:
    """Recorded :class:`DcbEvent` paired with its assigned store ``position``."""

    event: DcbEvent
    position: int


class AbstractDcbReadResponse(Iterator[DcbSequencedEvent], ABC):
    """
    Iterator of :class:`DcbSequencedEvent` instances returned by
    :meth:`AbstractDcbRecorder.read`.
    """

    @property
    @abstractmethod
    def head(self) -> int | None:
        """
        Highest known sequence position covered by this read response, or `None`.
        """

    # @abstractmethod
    # @override
    # def __next__(self) -> DcbSequencedEvent:
    #     pass  # pragma: no cover


class AbstractDcbRecorder(AbstractTrackingRecorder, ABC):
    """Abstract interface for Dynamic Consistency Boundaries (DCB) event recorders."""

    @abstractmethod
    def head(self) -> int | None:
        """Return the highest recorded sequence position, or `None` if empty."""

    @abstractmethod
    def read(
        self,
        query: DcbQuery | None = None,
        *,
        backwards: bool = False,
        after: int | None = None,
        limit: int | None = None,
    ) -> AbstractDcbReadResponse:
        """Return matching events in sequence order (or reverse if ``backwards`` is
        ``True``).

        Filters to positions strictly greater than ``after`` when reading forwards,
        or strictly less than ``after`` when ``backwards`` is ``True``.
        """

    @abstractmethod
    def append(
        self,
        events: Sequence[DcbEvent],
        condition: DcbAppendCondition | None = None,
        tracking: TrackingInfo | None = None,
    ) -> int:
        """Atomically append ``events`` and optional ``tracking`` notification.

        Returns the sequence position of the last appended event, or ``0`` if
        ``events`` is empty. Raises :class:`~eventsourcing.errors.IntegrityError`
        if ``condition`` fails.
        """

    @abstractmethod
    def subscribe(
        self,
        query: DcbQuery | None = None,
        *,
        after: int | None = None,
    ) -> AbstractDcbSubscription[AbstractDcbRecorder]:
        """Return a blocking subscription yielding matching events after ``after``.

        Yields existing matching events up to the current head, then blocks for
        newly appended events until :meth:`~AbstractDcbSubscription.stop` is called
        or the context manager exits.
        """


class AbstractDcbSubscription[TDcbRecorder: AbstractDcbRecorder](
    Iterator[DcbSequencedEvent], ABC
):
    """
    Context-managed iterator yielding `DcbSequencedEvent` records from a DCB recorder.
    """

    def __init__(
        self,
        recorder: TDcbRecorder,
        query: DcbQuery | None = None,
        after: int | None = None,
    ) -> None:
        self._recorder = recorder
        self._query = query
        self._has_been_entered = False
        self._has_been_stopped = False
        self._last_position: int = after or 0

    def __enter__(self) -> Self:
        if self._has_been_entered:
            msg = "Already entered subscription context manager"
            raise ProgrammingError(msg)
        self._has_been_entered = True
        return self

    def __exit__(self, *args: object, **kwargs: Any) -> None:
        if not self._has_been_entered:
            msg = "Not already entered subscription context manager"
            raise ProgrammingError(msg)
        self.stop()

    def stop(self) -> None:
        """Stops the subscription."""
        self._has_been_stopped = True

    @override
    def __iter__(self) -> Self:
        return self

    @abstractmethod
    @override
    def __next__(self) -> DcbSequencedEvent:
        """Returns the next sequenced event in the sequence."""


class TaggedDecisionMapper[TDecision](
    AbstractMapper[Tagged[TDecision], TDecision, DcbEvent]
):
    """
    Maps between `~eventsourcing.domain.Tagged` domain envelopes
    and `DcbEvent` storage records.
    """

    def __init__(
        self,
        transcoder: AbstractTranscoder[TDecision],
        compressor: AbstractCompressor | None = None,
        cipher: AbstractCipher | None = None,
    ):
        self.transcoder = transcoder
        self.compressor = compressor
        self.cipher = cipher

    def to_storage(self, envelope: Tagged[TDecision]) -> DcbEvent:
        """Serialises a `~eventsourcing.domain.Tagged` envelope into a `DcbEvent`."""
        data = self.transcoder.encode(envelope.decision)
        if self.compressor:
            data = self.compressor.compress(data)
        if self.cipher:
            data = self.cipher.encrypt(data)
        return DcbEvent(
            type=get_topic(type(envelope.decision)),
            data=data,
            tags=envelope.tags,
            event_id=envelope.event_id,
            metadata=envelope.metadata,
        )

    def to_domain(self, serialized: DcbEvent) -> Tagged[TDecision]:
        """Deserialises a `DcbEvent` into a `~eventsourcing.domain.Tagged` envelope."""
        data = serialized.data
        if self.cipher:
            data = self.cipher.decrypt(data)
        if self.compressor:
            data = self.compressor.decompress(data)
        return Tagged(
            tags=serialized.tags,
            decision=self.transcoder.decode(data, resolve_topic(serialized.type)),
            event_id=serialized.event_id,
            metadata=serialized.metadata,
        )


class DcbEventStore[TDecision](WorksWithDecisions[TDecision]):
    """
    High-level DCB event store reading and appending `~eventsourcing.domain.Tagged`
    decisions using `~eventsourcing.domain.Selector` boundaries.
    """

    def __init__(
        self, mapper: TaggedDecisionMapper[TDecision], recorder: AbstractDcbRecorder
    ):
        """
        Initialises the store with a ``mapper`` and ``recorder``.
        """
        self.mapper = mapper
        self.recorder = recorder

    def append(
        self,
        events: Sequence[Tagged[TDecision]],
        cb: Selector | Sequence[Selector] | None = None,
        after: int | None = None,
        tracking: TrackingInfo | None = None,
    ) -> int:
        """
        Appends ``events`` subject to consistency boundary ``cb`` after position
        ``after``, returning the last assigned sequence position.
        """
        condition = (
            None
            if cb is None and after is None
            else DcbAppendCondition(
                fail_if_events_match=self._cb_to_dcb_query(cb),
                after=after,
            )
        )
        return self.recorder.append(
            events=[self.mapper.to_storage(e) for e in events],
            condition=condition,
            tracking=tracking,
        )

    def read(
        self,
        cb: Selector | Sequence[Selector] | None = None,
        *,
        backwards: bool = False,
        after: int | None = None,
        limit: int | None = None,
    ) -> DcbEventStoreReadResponse[TDecision]:
        """
        Reads `~eventsourcing.domain.Tagged` events matching consistency boundary
        ``cb`` and returns a `DcbEventStoreReadResponse`.
        """
        query = self._cb_to_dcb_query(cb)
        read_response = self.recorder.read(
            query=query,
            backwards=backwards,
            after=after,
            limit=limit,
        )
        return DcbEventStoreReadResponse(read_response, self.mapper)

    @staticmethod
    def _cb_to_dcb_query(
        cb: Selector | Sequence[Selector] | None = None,
    ) -> DcbQuery:
        cb_sequence = [cb] if isinstance(cb, Selector) else cb or []
        return DcbQuery(
            items=[
                DcbQueryItem(
                    types=[get_topic(t) for t in s.types],
                    tags=list(s.tags),
                )
                for s in cb_sequence
            ]
        )


class DcbEventStoreReadResponse[TDecision](Iterator[Tagged[TDecision]]):
    """
    Iterator of deserialised `~eventsourcing.domain.Tagged` envelopes
    exposing the read `head` position.
    """

    def __init__(
        self,
        dcb_read_response: AbstractDcbReadResponse,
        mapper: TaggedDecisionMapper[TDecision],
    ):
        self._dcb_read_response = dcb_read_response
        self._mapper = mapper
        self._last_seen_position: int | None = None

    @property
    def head(self) -> int | None:
        """
        Highest recorded sequence position covered by this read response, or `None`.
        """
        return self._dcb_read_response.head

    @property
    def last_seen_position(self) -> int | None:
        """
        Highest received sequence position seen by this read response, or `None`.
        """
        return self._last_seen_position

    @override
    def __next__(self) -> Tagged[TDecision]:
        """
        Deserialises and returns the next `~eventsourcing.domain.Tagged` envelope.
        """
        sequenced = self._dcb_read_response.__next__()
        if (
            self._last_seen_position is None
            or sequenced.position > self._last_seen_position
        ):
            self._last_seen_position = sequenced.position
        with clear_metadata():
            try:
                return self._mapper.to_domain(sequenced.event)
            except Exception as e:
                msg = (
                    f"Failed to deserialise sequenced event"
                    f" at position {sequenced.position}"
                )
                raise MapperDeserialisationError(msg) from e


class DcbListenNotifySubscription[TRecorder: AbstractDcbRecorder](
    AbstractDcbSubscription[TRecorder]
):
    """Base DCB subscription combining catch-up reads with push notifications."""

    def __init__(
        self,
        recorder: TRecorder,
        query: DcbQuery | None = None,
        after: int | None = None,
    ) -> None:
        super().__init__(recorder=recorder, query=query, after=after)
        self.select_limit = 500
        self._events: Sequence[DcbSequencedEvent] = []
        self._events_index: int = 0
        self._events_queue: Queue[Sequence[DcbSequencedEvent]] = Queue(maxsize=10)
        self._has_been_notified = threading.Event()
        self._thread_error: BaseException | None = None
        self._listen()
        self._pull_thread = threading.Thread(target=self._loop_on_pull)
        self._pull_thread.start()

    def _listen(self) -> None:
        """Hook for subclasses to subscribe to notifications before polling starts."""

    def _maybe_set_thread_error(self, e: BaseException) -> None:
        if self._thread_error is None:
            self._thread_error = e

    def _maybe_raise_thread_error(self) -> None:
        if self._thread_error is not None:
            raise self._thread_error

    @override
    def __exit__(self, *args: object, **kwargs: Any) -> None:
        try:
            super().__exit__(*args, **kwargs)
        finally:
            self._pull_thread.join()

    @override
    def stop(self) -> None:
        """Stops the subscription."""
        super().stop()
        self._events_queue.shutdown(  # pyright: ignore[reportAttributeAccessIssue]
            immediate=True
        )
        self._has_been_notified.set()

    @override
    def __next__(self) -> DcbSequencedEvent:
        # If necessary, get a new list of events from the recorder.
        if self._events_index == len(self._events) and not self._has_been_stopped:
            try:
                self._events = self._events_queue.get()
            except ShutDown:
                pass
            else:
                self._events_queue.task_done()
                self._events_index = 0

        # Stop the iteration if subscription has been stopped.
        if self._has_been_stopped:
            self._maybe_raise_thread_error()
            msg = "Subscription has been stopped"
            raise CancelledByUserError(msg)

        # Return an event from previously obtained list.
        event = self._events[self._events_index]
        self._events_index += 1
        return event

    def _loop_on_pull(self) -> None:
        try:
            self._pull()  # Already recorded events.
            while not self._has_been_stopped:
                self._has_been_notified.wait()
                self._pull()  # Newly recorded events.
        except BaseException as e:  # pragma: no cover
            self._maybe_set_thread_error(e)
            self.stop()

    def _pull(self) -> None:
        while not self._has_been_stopped:
            self._has_been_notified.clear()
            events = list(
                self._recorder.read(
                    query=self._query,
                    after=self._last_position,
                    limit=self.select_limit,
                )
            )
            if len(events) > 0:
                try:
                    self._events_queue.put(events)
                except ShutDown:  # pragma: no cover
                    # TODO: Cover this with a test...
                    break
                self._last_position = events[-1].position
            if len(events) < self.select_limit:
                break


class DcbInfrastructureFactory(BaseInfrastructureFactory, ABC):
    """
    Abstract infrastructure factory for constructing `AbstractDcbRecorder` instances.
    """

    @override
    @classmethod
    def set_defaults(cls, env: Environment) -> None:
        super().set_defaults(env)
        if env.get(cls.PERSISTENCE_MODULE) is None:
            env[cls.PERSISTENCE_MODULE] = "eventsourcing.popo"

    @abstractmethod
    def dcb_recorder(self) -> AbstractDcbRecorder:
        """Constructs and returns the configured `AbstractDcbRecorder`."""


class SimpleDcbReadResponse(AbstractDcbReadResponse):
    """
    In-memory `AbstractDcbReadResponse` wrapping an iterator of `DcbSequencedEvent`
    items and a ``head`` position.
    """

    def __init__(self, events: Iterator[DcbSequencedEvent], head: int | None = None):
        self.events = events
        self._head = head

    @property
    @override
    def head(self) -> int | None:
        return self._head

    @override
    def __next__(self) -> DcbSequencedEvent:
        return next(self.events)

    # def next_batch(self) -> list[DcbSequencedEvent]:
    #     """
    #     Returns a batch of events as a list.
    #     Updates the head position similar to __next__.
    #     """
    #     result = []
    #     max_batch_size = 100
    #
    #     # Get up to max_batch_size events from the iterator
    #     try:
    #         for _ in range(max_batch_size):
    #             event = next(self.events)
    #             if not self._head_was_given:
    #                 self._head = event.position
    #             result.append(event)
    #     except StopIteration:
    #         pass
    #     return result
