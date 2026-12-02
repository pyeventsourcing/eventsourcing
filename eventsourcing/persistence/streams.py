from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field
from threading import Event, Thread
from typing import TYPE_CHECKING, Any, Self, get_origin, override

from eventsourcing.common import WorksWithDecisions
from eventsourcing.domain import NIL_UUID, StreamEvent
from eventsourcing.errors import MapperDeserialisationError, ProgrammingError
from eventsourcing.metadata import null_metadata_in_context
from eventsourcing.persistence.common import (
    BaseInfrastructureFactory,
    Cipher,
    Compressor,
    Queue,
    Recorder,
    ShutDown,
    TrackingRecorder,
    Transcoder,
)
from eventsourcing.types import EventEnvelopeProtocol
from eventsourcing.utils import Environment, get_topic, resolve_topic, strtobool

if TYPE_CHECKING:
    from uuid import UUID


class AggregateRecorder(Recorder, ABC):
    """Abstract base class for inserting and selecting stored events."""

    @abstractmethod
    def insert_events(
        self, stored_events: Sequence[StoredEvent], **kwargs: Any
    ) -> int | None:
        """Writes stored events into database."""

    @abstractmethod
    def select_events(
        self,
        stream_id: str,
        *,
        gt: int | None = None,
        lte: int | None = None,
        desc: bool = False,
        limit: int | None = None,
    ) -> Sequence[StoredEvent]:
        """Reads stored events from database."""


@dataclass(frozen=True, kw_only=True)
class StoredEvent:
    """Frozen dataclass that represents :class:`~eventsourcing.domain.DomainEvent`
    objects, such as aggregate :class:`~eventsourcing.domain.Aggregate.Event`
    objects and :class:`~eventsourcing.domain.Snapshot` objects.
    """

    stream_id: str
    """ID of the originating aggregate."""
    stream_position: int
    """Position in an aggregate sequence."""
    topic: str
    """Topic of a domain event object class."""
    state: bytes
    """Serialised state of a domain event object."""
    event_id: UUID = NIL_UUID
    """Optional event ID."""
    metadata: dict[str, str] = field(default_factory=dict)
    """Serialised metadata."""


@dataclass(frozen=True, kw_only=True)
class Notification(StoredEvent):
    """Frozen dataclass that represents domain event notifications."""

    id: int
    """Position in an application sequence."""


class ApplicationRecorder(AggregateRecorder):
    """Abstract base class for recording events in both aggregate
    and application sequences.
    """

    @abstractmethod
    def select_notifications(
        self,
        start: int | None,
        limit: int,
        stop: int | None = None,
        topics: Sequence[str] = (),
        *,
        inclusive_of_start: bool = True,
    ) -> Sequence[Notification]:
        """Returns a list of Notification objects representing events from an
        application sequence. If `inclusive_of_start` is True (the default),
        the returned Notification objects will have IDs greater than or equal
        to `start` and less than or equal to `stop`. If `inclusive_of_start`
        is False, the Notification objects will have IDs greater than `start`
        and less than or equal to `stop`.
        """

    @abstractmethod
    def max_notification_id(self) -> int | None:
        """Returns the largest notification ID in an application sequence,
        or None if no stored events have been recorded.
        """

    @abstractmethod
    def subscribe(
        self, gt: int | None = None, topics: Sequence[str] = ()
    ) -> ApplicationRecorderSubscription[ApplicationRecorder]:
        """Returns an iterator of Notification objects representing events from an
        application sequence.

        The iterator will block after the last recorded event has been yielded, but
        will then continue yielding newly recorded events when they are recorded.

        Notifications will have IDs greater than the optional `gt` argument.
        """


class ProcessRecorder(TrackingRecorder, ApplicationRecorder, ABC):
    pass


@dataclass(frozen=True)
class Recording[TEnvelope: EventEnvelopeProtocol[Any]]:
    """Represents the recording of a domain event."""

    domain_event: TEnvelope
    """The domain event that has been recorded."""


class EventStore[TDecision]:
    """Stores and retrieves domain events."""

    def __init__(
        self,
        mapper: Mapper[StreamEvent[TDecision], TDecision],
        recorder: AggregateRecorder,
    ):
        self.mapper = mapper
        self.recorder = recorder

    def put(
        self,
        domain_events: Sequence[StreamEvent[TDecision]],
        **kwargs: Any,
    ) -> int | None:
        """Stores domain events in aggregate sequence."""
        stored_events = [self.mapper.to_stored_event(d) for d in domain_events]
        return self.recorder.insert_events(stored_events, **kwargs)

    def get(
        self,
        stream_id: str,
        *,
        gt: int | None = None,
        lte: int | None = None,
        desc: bool = False,
        limit: int | None = None,
    ) -> Iterator[StreamEvent[TDecision]]:
        """Retrieves domain events from aggregate sequence."""
        with null_metadata_in_context():
            return map(
                self.mapper.to_domain_event,
                self.recorder.select_events(
                    stream_id=stream_id,
                    gt=gt,
                    lte=lte,
                    desc=desc,
                    limit=limit,
                ),
            )


class InfrastructureFactory[TTrackingRecorder: TrackingRecorder](
    BaseInfrastructureFactory
):
    """Abstract base class for Application factories."""

    MAPPER_TOPIC = "MAPPER_TOPIC"
    IS_SNAPSHOTTING_ENABLED = "IS_SNAPSHOTTING_ENABLED"
    APPLICATION_RECORDER_TOPIC = "APPLICATION_RECORDER_TOPIC"
    TRACKING_RECORDER_TOPIC = "TRACKING_RECORDER_TOPIC"
    PROCESS_RECORDER_TOPIC = "PROCESS_RECORDER_TOPIC"

    @override
    @classmethod
    def set_defaults(cls: type[Self], env: Environment) -> None:
        super().set_defaults(env)
        if env.get(cls.PERSISTENCE_MODULE) is None:
            env[cls.PERSISTENCE_MODULE] = "eventsourcing.popo"

    def mapper[TDecision](
        self,
        transcoder: Transcoder[TDecision] | None = None,
        mapper_class: type[StreamEventMapper[TDecision]] | None = None,
    ) -> StreamEventMapper[TDecision]:
        """Constructs a mapper."""
        # Resolve MAPPER_TOPIC if no given class.
        if mapper_class is None:
            mapper_topic = self.env.get(self.MAPPER_TOPIC)
            if mapper_topic:
                mapper_class = resolve_topic(mapper_topic)
        if mapper_class is None:
            mapper_class = StreamEventMapper[TDecision]

        # Check we have a mapper class.
        assert mapper_class is not None
        origin_mapper_class = get_origin(mapper_class) or mapper_class
        assert isinstance(origin_mapper_class, type), mapper_class
        assert issubclass(origin_mapper_class, StreamEventMapper), mapper_class

        # Construct and return a mapper.
        return mapper_class(
            transcoder=transcoder or self.transcoder(),
            cipher=self.cipher(),
            compressor=self.compressor(),
        )

    def event_store[TDecision](
        self,
        mapper: Mapper[StreamEvent[TDecision], TDecision] | None = None,
        recorder: AggregateRecorder | None = None,
    ) -> EventStore[TDecision]:
        """Constructs an event store."""
        return EventStore(
            mapper=mapper or self.mapper(),
            recorder=recorder or self.application_recorder(),
        )

    @abstractmethod
    def aggregate_recorder(self, purpose: str = "events") -> AggregateRecorder:
        """Constructs an aggregate recorder."""

    @abstractmethod
    def application_recorder(self) -> ApplicationRecorder:
        """Constructs an application recorder."""

    @abstractmethod
    def tracking_recorder(
        self, tracking_recorder_class: type[TTrackingRecorder] | None = None
    ) -> TTrackingRecorder:
        """Constructs a tracking recorder."""

    @abstractmethod
    def process_recorder(self) -> ProcessRecorder:
        """Constructs a process recorder."""

    def is_snapshotting_enabled(self) -> bool:
        """Decides whether or not snapshotting is enabled by
        reading environment variable 'IS_SNAPSHOTTING_ENABLED'.
        Snapshotting is not enabled by default.
        """
        return strtobool(self.env.get(self.IS_SNAPSHOTTING_ENABLED, "no"))


class ApplicationRecorderSubscription[
    TApplicationRecorder: ApplicationRecorder,
](
    Iterator[Notification],
):
    def __init__(
        self,
        recorder: TApplicationRecorder,
        gt: int | None = None,
        topics: Sequence[str] = (),
    ) -> None:
        self._recorder = recorder
        self._last_notification_id = gt
        self._topics = topics
        self._has_been_entered = False
        self._has_been_stopped = False

    @override
    def __iter__(self) -> Self:
        return self

    @abstractmethod
    @override
    def __next__(self) -> Notification:
        """Returns the next Notification object in the application sequence."""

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

    @abstractmethod
    def stop(self) -> None:
        """Stops the subscription."""
        self._has_been_stopped = True


class ListenNotifyApplicationRecorderSubscription[
    TApplicationRecorder: ApplicationRecorder
](ApplicationRecorderSubscription[TApplicationRecorder]):
    def __init__(
        self,
        recorder: TApplicationRecorder,
        gt: int | None = None,
        topics: Sequence[str] = (),
    ) -> None:
        super().__init__(recorder=recorder, gt=gt, topics=topics)
        self._select_limit = 500
        self._notifications: Sequence[Notification] = []
        self._notifications_index: int = 0
        self._notifications_queue: Queue[Sequence[Notification]] = Queue(maxsize=10)
        self._has_been_notified = Event()
        self._thread_error: BaseException | None = None
        self._listen()
        self._pull_thread = Thread(target=self._loop_on_pull)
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
        self._notifications_queue.shutdown(  # pyright: ignore[reportAttributeAccessIssue]
            immediate=True
        )
        self._has_been_notified.set()

    @override
    def __next__(self) -> Notification:
        # If necessary, get a new list of notifications from the recorder.
        if (
            self._notifications_index == len(self._notifications)
            and not self._has_been_stopped
        ):
            try:
                self._notifications = self._notifications_queue.get()
            except ShutDown:
                pass
            else:
                self._notifications_queue.task_done()
                self._notifications_index = 0

        # Stop the iteration if subscription has been stopped.
        if self._has_been_stopped:
            self._maybe_raise_thread_error()
            raise StopIteration

        # Return a notification from previously obtained list.
        notification = self._notifications[self._notifications_index]
        self._notifications_index += 1
        return notification

    def _loop_on_pull(self) -> None:
        try:
            self._pull()  # Already recorded events.
            while not self._has_been_stopped:
                self._has_been_notified.wait()
                self._pull()  # Newly recorded events.
        except BaseException as e:
            self._maybe_set_thread_error(e)
            self.stop()

    def _pull(self) -> None:
        while not self._has_been_stopped:
            self._has_been_notified.clear()
            notifications = self._recorder.select_notifications(
                start=self._last_notification_id or 0,
                limit=self._select_limit,
                topics=self._topics,
                inclusive_of_start=False,
            )
            if len(notifications) > 0:
                try:
                    self._notifications_queue.put(notifications)
                except ShutDown:
                    break
                self._last_notification_id = notifications[-1].id
            if len(notifications) < self._select_limit:
                break


class Mapper[TEnvelope: EventEnvelopeProtocol[Any], TDecision](
    WorksWithDecisions[TDecision], ABC
):
    """
    Abstract base class for converting between domain event
    objects and :class:`StoredEvent` objects.
    """

    def __init__(
        self,
        transcoder: Transcoder[TDecision],
        compressor: Compressor | None = None,
        cipher: Cipher | None = None,
    ):
        self.transcoder = transcoder
        self.compressor = compressor
        self.cipher = cipher

    @abstractmethod
    def to_stored_event(self, domain_event: TEnvelope) -> StoredEvent:
        """Converts the given domain event to a :class:`StoredEvent` object."""

    @abstractmethod
    def to_domain_event(self, stored_event: StoredEvent) -> TEnvelope:
        """Converts the given :class:`StoredEvent` to a domain event object."""


class StreamEventMapper[TDecision](Mapper[StreamEvent[TDecision], TDecision]):
    @override
    def to_stored_event(self, domain_event: StreamEvent[TDecision]) -> StoredEvent:
        topic = get_topic(type(domain_event.decision))
        stored_state = self.transcoder.encode(domain_event.decision)
        if self.compressor:
            stored_state = self.compressor.compress(stored_state)
        if self.cipher:
            stored_state = self.cipher.encrypt(stored_state)
        return StoredEvent(
            stream_id=domain_event.stream_id,
            stream_position=domain_event.stream_position,
            topic=topic,
            state=stored_state,
            event_id=domain_event.event_id,
            metadata=domain_event.metadata,
        )

    @override
    def to_domain_event(self, stored_event: StoredEvent) -> StreamEvent[TDecision]:
        stored_state = stored_event.state
        try:
            if self.cipher:
                stored_state = self.cipher.decrypt(stored_state)
            if self.compressor:
                stored_state = self.compressor.decompress(stored_state)
            cls = resolve_topic(stored_event.topic)
            decision = self.transcoder.decode(stored_state, cls)
        except Exception as e:
            msg = (
                f"Failed to deserialise state of stored event with "
                f"topic '{stored_event.topic}', "
                f"stream_id '{stored_event.stream_id}' and "
                f"stream_position {stored_event.stream_position}: {e}"
            )
            raise MapperDeserialisationError(msg) from e
        else:
            return StreamEvent(
                decision=decision,
                event_id=stored_event.event_id,
                metadata=stored_event.metadata,
                stream_id=stored_event.stream_id,
                stream_position=stored_event.stream_position,
            )
