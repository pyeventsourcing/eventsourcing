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
    types: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)


@dataclass
class DcbQuery:
    items: list[DcbQueryItem] = field(default_factory=list)


@dataclass
class DcbAppendCondition:
    fail_if_events_match: DcbQuery = field(default_factory=DcbQuery)
    after: int | None = None


@dataclass(kw_only=True)
class DcbEvent:
    type: str
    data: bytes
    tags: list[str] = field(default_factory=list)
    event_id: UUID
    metadata: dict[str, str] = field(default_factory=dict)


@dataclass
class DcbSequencedEvent:
    event: DcbEvent
    position: int


class DcbReadResponse(Iterator[DcbSequencedEvent], ABC):
    @property
    @abstractmethod
    def head(self) -> int | None:
        pass  # pragma: no cover

    @abstractmethod
    @override
    def __next__(self) -> DcbSequencedEvent:
        pass  # pragma: no cover

    # @abstractmethod
    # def next_batch(self) -> list[DcbSequencedEvent]:
    #     """
    #     Returns a batch of events as a list.
    #     Updates the head position similar to __next__.
    #     """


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
    @abstractmethod
    def head(self) -> int | None:
        """
        Returns the highest integer sequence position in the database,
        or None if no events have been recorded.
        """

    @abstractmethod
    def read(
        self,
        query: DcbQuery | None = None,
        *,
        backwards: bool = False,
        after: int | None = None,
        limit: int | None = None,
    ) -> DcbReadResponse:
        """
        Returns all events, unless 'after' is given then only those with position
        greater than 'after', and unless any query items are given, then only those
        that match at least one query item. An event matches a query item if its type
        is in the item types or there are no item types, and if all the item tags are
        in the event tags.
        """

    @abstractmethod
    def append(
        self,
        events: Sequence[DcbEvent],
        condition: DcbAppendCondition | None = None,
        tracking: Tracking | None = None,
    ) -> int:
        """
        Appends given events to the event store, unless the condition fails.
        """

    @abstractmethod
    def subscribe(
        self,
        query: DcbQuery | None = None,
        *,
        after: int | None = None,
    ) -> DcbSubscription[Self]:
        """
        Returns all events, unless 'after' is given then only those with position
        greater than 'after', and unless any query items are given, then only those
        that match at least one query item. An event matches a query item if its type
        is in the item types or there are no item types, and if all the item tags are
        in the event tags. The subscription will block when the last recorded event
        is received, and then continue when new events are recorded.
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
