from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from time import monotonic, sleep
from typing import TYPE_CHECKING, Any, override

from eventsourcing.errors import ProgrammingError, WaitInterruptedError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from threading import Event
    from typing import Self
    from uuid import UUID

    from eventsourcing.persistence import Tracking


@dataclass
class DcbQueryItem:
    """Single selection criterion within a :class:`DcbQuery`.

    An event matches if its ``type`` is in ``types`` (or ``types`` is empty)
    AND all tags in ``tags`` are present in the event's ``tags``.
    """

    types: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


@dataclass
class DcbQuery:
    """Filter selecting events across an event store.

    An event matches if it satisfies at least one item in ``items``,
    or if ``items`` is empty.
    """

    items: list[DcbQueryItem] = field(default_factory=list)


@dataclass
class DcbAppendCondition:
    """Optimistic concurrency guard for :meth:`DcbRecorder.append`.

    Causes :meth:`~DcbRecorder.append` to raise
    :class:`~eventsourcing.persistence.IntegrityError` if any event recorded
    strictly after ``after`` (or from the beginning if ``after`` is ``None``)
    matches ``fail_if_events_match``.
    """

    fail_if_events_match: DcbQuery = field(default_factory=DcbQuery)
    after: int | None = None


@dataclass(kw_only=True)
class DcbEvent:
    """Serialised domain event appended or read from a :class:`DcbRecorder`."""

    type: str
    """Event type name used for filtering and deserialisation."""

    data: bytes
    """Serialised event payload."""

    tags: list[str] = field(default_factory=list)
    """Consistency boundary tags associated with the event."""

    event_id: UUID
    """Unique identifier for the domain event."""

    metadata: dict[str, str] = field(default_factory=dict)
    """Arbitrary key-value metadata stored alongside the event."""


@dataclass
class DcbSequencedEvent:
    """Recorded :class:`DcbEvent` paired with its assigned store ``position``."""

    event: DcbEvent
    position: int


class DcbReadResponse(Iterator[DcbSequencedEvent], ABC):
    """
    Iterator of :class:`DcbSequencedEvent` instances returned by
    :meth:`DcbRecorder.read`.
    """

    @property
    @abstractmethod
    def head(self) -> int | None:
        """
        Highest known sequence position covered by this read response, or ``None``.
        """

    # @abstractmethod
    # @override
    # def __next__(self) -> DcbSequencedEvent:
    #     pass  # pragma: no cover



class Recorder:
    pass


class TrackingRecorder(Recorder, ABC):
    """Abstract base class for recorders that record tracking
    objects atomically with other state.
    """

    @abstractmethod
    def insert_tracking(self, tracking: Tracking) -> None:
        """Records a tracking object."""

    @abstractmethod
    def max_tracking_id(self, context_name: str) -> int | None:
        """Returns the largest notification ID across all recorded tracking objects
        for the named application, or None if no tracking objects have been recorded.
        """

    def has_tracking_id(self, context_name: str, notification_id: int | None) -> bool:
        """Returns True if given notification_id is None or a tracking
        object with the given context_name and a notification ID greater
        than or equal to the given notification_id has been recorded.
        """
        if notification_id is None:
            return True
        max_tracking_id = self.max_tracking_id(context_name)
        return max_tracking_id is not None and max_tracking_id >= notification_id

    def wait(
        self,
        context_name: str,
        notification_id: int | None,
        timeout: float = 1.0,
        interrupt: Event | None = None,
    ) -> None:
        """Block until a tracking object with the given application name and a
        notification ID greater than equal to the given value has been recorded.

        Polls max_tracking_id() with exponential backoff until the timeout
        is reached, or until the optional interrupt event is set.

        The timeout argument should be a floating point number specifying a
        timeout for the operation in seconds (or fractions thereof). The default
        is 1.0 seconds.

        Raises TimeoutError if the timeout is reached.

        Raises WaitInterruptError if the `interrupt` is set before `timeout` is reached.
        """
        deadline = monotonic() + timeout
        sleep_interval_ms = 100.0
        max_sleep_interval_ms = 800.0
        while True:
            if self.has_tracking_id(context_name, notification_id):
                break
            if interrupt:
                if interrupt.wait(timeout=sleep_interval_ms / 1000):
                    raise WaitInterruptedError
            else:
                sleep(sleep_interval_ms / 1000)
            remaining = deadline - monotonic()
            if remaining < 0:
                msg = (
                    f"Timed out waiting for notification {notification_id} "
                    f"from application '{context_name}' to be processed"
                )
                raise TimeoutError(msg)
            sleep_interval_ms = min(
                sleep_interval_ms * 2, remaining * 1000, max_sleep_interval_ms
            )


class DcbRecorder(TrackingRecorder, ABC):
    """Abstract interface for Dynamic Consistency Boundary (DCB) event recorders."""

    @abstractmethod
    def head(self) -> int | None:
        """Return the highest recorded sequence position, or ``None`` if empty."""

    @abstractmethod
    def read(
        self,
        query: DcbQuery | None = None,
        *,
        backwards: bool = False,
        after: int | None = None,
        limit: int | None = None,
    ) -> DcbReadResponse:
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
        tracking: Tracking | None = None,
    ) -> int:
        """Atomically append ``events`` and optional ``tracking`` notification.

        Returns the sequence position of the last appended event, or ``0`` if
        ``events`` is empty. Raises :class:`~eventsourcing.persistence.IntegrityError`
        if ``condition`` fails.
        """

    @abstractmethod
    def subscribe(
        self,
        query: DcbQuery | None = None,
        *,
        after: int | None = None,
    ) -> DcbSubscription[Self]:
        """Return a blocking subscription yielding matching events after ``after``.

        Yields existing matching events up to the current head, then blocks for
        newly appended events until :meth:`~DcbSubscription.stop` is called or the
        context manager exits.
        """

class DcbSubscription[TDcbRecorder: DcbRecorder](Iterator[DcbSequencedEvent]):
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
