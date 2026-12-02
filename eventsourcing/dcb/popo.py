from __future__ import annotations

import contextlib
from copy import deepcopy
from itertools import islice
from typing import TYPE_CHECKING, override

from eventsourcing.dcb.api import (
    DcbAppendCondition,
    DcbEvent,
    DcbQuery,
    DcbReadResponse,
    DcbRecorder,
    DcbSequencedEvent,
)
from eventsourcing.dcb.persistence import (
    DcbInfrastructureFactory,
    DcbListenNotifySubscription,
)
from eventsourcing.persistence import IntegrityError, Tracking
from eventsourcing.popo import POPOFactory, POPOTrackingRecorder

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from threading import Event


class POPODcbRecorder(DcbRecorder, POPOTrackingRecorder):
    """
    Thread-safe in-memory `DcbRecorder` implementation.
    """
    def __init__(self) -> None:
        super().__init__()
        self.events: list[DcbSequencedEvent] = []
        self.position_sequence = self._position_sequence_generator()
        self._listeners: set[Event] = set()

    @override
    def head(self) -> int | None:
        with self._database_lock:
            return self.events[-1].position if self.events else None

    @override
    def read(
        self,
        query: DcbQuery | None = None,
        *,
        backwards: bool = False,
        after: int | None = None,
        limit: int | None = None,
    ) -> DcbReadResponse:
        query = query or DcbQuery()
        if after is None:
            start = None
        elif backwards is False:
            start = after + 1
        else:
            start = after - 1

        with self._database_lock:
            all_events = reversed(self.events) if backwards else self.events
            events_generator = (
                event
                for event in all_events
                if (
                    start is None
                    or (
                        event.position <= start
                        if backwards
                        else event.position >= start
                    )
                )
                and (
                    not query.items
                    or any(
                        (not item.types or event.event.type in item.types)
                        and (set(event.event.tags) >= set(item.tags))
                        for item in query.items
                    )
                )
            )

            events = [deepcopy(event) for event in islice(events_generator, limit)]

            head = None
            if limit is None and start is None:
                head = self.events[-1].position if self.events else None
            elif backwards is False:
                if start is not None and start >= 2:
                    head = None
                elif limit is not None:
                    head = events[-1].position if events else None
                elif start is not None and start < 2:
                    head = self.events[-1].position if self.events else None
            elif limit is not None:
                head = None
            elif start is not None:
                head = (
                    max(0, min(start, self.events[-1].position))
                    if self.events
                    else None
                )

            # TODO: Change the previous few lines to actually be an iterator.
            return SimpleDcbReadResponse(iter(events), head)

    @override
    def append(
        self,
        events: Sequence[DcbEvent],
        condition: DcbAppendCondition | None = None,
        tracking: Tracking | None = None,
    ) -> int:
        with self._database_lock:
            if condition is not None:
                read_response = self.read(
                    query=condition.fail_if_events_match,
                    after=condition.after,
                    limit=1,
                )
                try:
                    next(read_response)
                except StopIteration:
                    pass
                else:
                    raise IntegrityError(condition)
            if tracking is not None:
                self._assert_tracking_uniqueness(tracking)
                self._insert_tracking(tracking)
            if events:
                sequenced_events = (
                    DcbSequencedEvent(
                        position=next(self.position_sequence),
                        event=deepcopy(event),
                    )
                    for event in events
                )
                self.events.extend(sequenced_events)
                self._notify_listeners()
                return self.events[-1].position
            return 0

    def _position_sequence_generator(self) -> Iterator[int]:
        position = 1
        while True:
            yield position
            position += 1

    @override
    def subscribe(
        self,
        query: DcbQuery | None = None,
        *,
        after: int | None = None,
    ) -> InMemorySubscription:
        return InMemorySubscription(self, query=query, after=after)

    def listen(self, event: Event) -> None:
        self._listeners.add(event)

    def unlisten(self, event: Event) -> None:
        with contextlib.suppress(KeyError):
            self._listeners.remove(event)

    def _notify_listeners(self) -> None:
        for listener in self._listeners:
            listener.set()


class InMemorySubscription(DcbListenNotifySubscription[POPODcbRecorder]):
    def __init__(
        self,
        recorder: POPODcbRecorder,
        query: DcbQuery | None = None,
        after: int | None = None,
    ) -> None:
        super().__init__(recorder=recorder, query=query, after=after)
        self._recorder.listen(self._has_been_notified)

    @override
    def stop(self) -> None:
        super().stop()
        self._recorder.unlisten(self._has_been_notified)


class SimpleDcbReadResponse(DcbReadResponse):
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


class POPODcbFactory(POPOFactory, DcbInfrastructureFactory):

    @override
    def dcb_recorder(self) -> DcbRecorder:
        return POPODcbRecorder()

    @override
    def close(self) -> None:
        pass


del DcbInfrastructureFactory
