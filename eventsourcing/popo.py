from __future__ import annotations

import contextlib
from collections import defaultdict
from copy import deepcopy
from itertools import islice
from threading import Event, RLock
from typing import TYPE_CHECKING, Any, override

from eventsourcing.errors import IntegrityError
from eventsourcing.persistence.common import (
    AbstractTrackingRecorder,
    TrackingInfo,
)
from eventsourcing.persistence.dcb import (
    AbstractDcbRecorder,
    DcbAppendCondition,
    DcbEvent,
    DcbInfrastructureFactory,
    DcbListenNotifySubscription,
    DcbQuery,
    DcbSequencedEvent,
    SimpleDcbReadResponse,
)
from eventsourcing.persistence.streams import (
    AbstractAggregateRecorder,
    AbstractApplicationRecorder,
    AbstractProcessRecorder,
    ListenNotifyApplicationRecorderSubscription,
    Notification,
    StreamEvent,
    StreamsInfrastructureFactory,
)
from eventsourcing.utils import resolve_topic, reversed_keys

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence


class POPORecorder:
    """Base in-memory recorder using thread-safe plain-old Python objects."""

    def __init__(self) -> None:
        self._database_lock = RLock()


class POPOAggregateRecorder(POPORecorder, AbstractAggregateRecorder):
    """Thread-safe in-memory recorder for aggregate event streams."""

    def __init__(self) -> None:
        super().__init__()
        self._stored_events: list[StreamEvent] = []
        self._stored_events_index: dict[str, dict[int, int]] = defaultdict(dict)

    @override
    def insert_events(
        self, stored_events: Sequence[StreamEvent], **kwargs: Any
    ) -> int | None:
        self._insert_events(stored_events, **kwargs)
        return None

    def _insert_events(
        self, stored_events: Sequence[StreamEvent], **kwargs: Any
    ) -> int | None:
        with self._database_lock:
            self._assert_uniqueness(stored_events, **kwargs)
            return self._update_table(stored_events, **kwargs)

    def _assert_uniqueness(
        self, stored_events: Sequence[StreamEvent], **_: Any
    ) -> None:
        new = set()
        for s in stored_events:
            # Check events don't already exist.
            if s.stream_position in self._stored_events_index[s.stream_id]:
                msg = f"Stored event already recorded: {s}"
                raise IntegrityError(msg)
            new.add((s.stream_id, s.stream_position))
        # Check new events are unique.
        if len(new) < len(stored_events):
            msg = f"Stored events are not unique: {stored_events}"
            raise IntegrityError(msg)

    def _update_table(
        self, stored_events: Sequence[StreamEvent], **_: Any
    ) -> int | None:
        notification_id: int | None = None
        for s in stored_events:
            self._stored_events.append(deepcopy(s))
            self._stored_events_index[s.stream_id][s.stream_position] = (
                len(self._stored_events) - 1
            )
            notification_id = len(self._stored_events)
        return notification_id

    @override
    def select_events(
        self,
        stream_id: str,
        *,
        gt: int | None = None,
        lte: int | None = None,
        desc: bool = False,
        limit: int | None = None,
    ) -> Sequence[StreamEvent]:
        with self._database_lock:
            results = []

            index = self._stored_events_index[stream_id]
            positions: Iterable[int]
            positions = reversed_keys(index) if desc else index.keys()
            for p in positions:
                if gt is not None and not p > gt:
                    continue
                if lte is not None and not p <= lte:
                    continue
                s = self._stored_events[index[p]]
                results.append(deepcopy(s))
                if len(results) == limit:
                    break
            return results


class POPOApplicationRecorder(POPOAggregateRecorder, AbstractApplicationRecorder):
    """
    Thread-safe in-memory recorder for application event streams and notifications.
    """

    def __init__(self) -> None:
        super().__init__()
        self._listeners: set[Event] = set()

    @override
    def insert_events(
        self, stored_events: Sequence[StreamEvent], **kwargs: Any
    ) -> int | None:
        notification_id = self._insert_events(stored_events, **kwargs)
        self._notify_listeners()
        return notification_id

    @override
    def select_notifications(
        self,
        start: int | None,
        limit: int,
        stop: int | None = None,
        topics: Sequence[str] = (),
        *,
        inclusive_of_start: bool = True,
    ) -> Sequence[Notification]:
        with self._database_lock:
            results = []
            if start is None:
                start = 1
                inclusive_of_start = True
            if not inclusive_of_start:
                start += 1
            start = max(start, 1)  # Don't use negative indexes!
            i = start - 1  # Zero-based indexing.
            while True:
                if stop is not None and i > stop - 1:
                    break
                try:
                    s = self._stored_events[i]
                except IndexError:
                    break
                i += 1
                if topics and s.topic not in topics:
                    continue
                n = Notification(
                    id=i,
                    stream_id=s.stream_id,
                    stream_position=s.stream_position,
                    topic=s.topic,
                    state=deepcopy(s.state),
                    event_id=s.event_id,
                    metadata=s.metadata,
                )
                results.append(n)
                if len(results) == limit:
                    break
            return results

    @override
    def max_notification_id(self) -> int | None:
        with self._database_lock:
            return len(self._stored_events) or None

    @override
    def subscribe(
        self, after: int | None = None, topics: Sequence[str] = ()
    ) -> POPOApplicationSubscription:
        return POPOApplicationSubscription(recorder=self, gt=after, topics=topics)

    def listen(self, event: Event) -> None:
        with self._database_lock:
            self._listeners.add(event)

    def unlisten(self, event: Event) -> None:
        with self._database_lock, contextlib.suppress(KeyError):
            self._listeners.remove(event)

    def _notify_listeners(self) -> None:
        with self._database_lock:
            listeners = list(self._listeners)
        for listener in listeners:
            listener.set()


class POPOApplicationSubscription(
    ListenNotifyApplicationRecorderSubscription[POPOApplicationRecorder]
):
    """In-memory push subscription for a `POPOApplicationRecorder`."""

    def __init__(
        self,
        recorder: POPOApplicationRecorder,
        gt: int | None = None,
        topics: Sequence[str] = (),
    ) -> None:
        assert isinstance(recorder, POPOApplicationRecorder)
        super().__init__(recorder=recorder, gt=gt, topics=topics)

    @override
    def _listen(self) -> None:
        self._recorder.listen(self._has_been_notified)

    @override
    def stop(self) -> None:
        super().stop()
        self._recorder.unlisten(self._has_been_notified)


class POPOTrackingRecorder(POPORecorder, AbstractTrackingRecorder):
    """Thread-safe in-memory tracking recorder."""

    def __init__(self) -> None:
        super().__init__()
        self._max_tracked_positions: dict[str, int | None] = defaultdict(lambda: None)

    def _assert_tracking_uniqueness(self, tracking: TrackingInfo) -> None:
        max_tracked_position = self._max_tracked_positions[tracking.context_name]
        if (
            max_tracked_position is not None
            and max_tracked_position >= tracking.position
        ):
            msg = (
                f"Tracking notification ID {tracking.position} "
                f"not greater than current max tracking ID {max_tracked_position}"
            )
            raise IntegrityError(msg)

    @override
    def insert_tracking_info(self, tracking: TrackingInfo) -> None:
        with self._database_lock:
            self._assert_tracking_uniqueness(tracking)
            self._insert_tracking_info(tracking)

    def _insert_tracking_info(self, tracking: TrackingInfo) -> None:
        self._max_tracked_positions[tracking.context_name] = tracking.position

    @override
    def max_tracked_position(self, context_name: str) -> int | None:
        with self._database_lock:
            return self._max_tracked_positions[context_name]


class POPOProcessRecorder(
    POPOTrackingRecorder, POPOApplicationRecorder, AbstractProcessRecorder
):
    """
    Thread-safe in-memory recorder combining
    application events and notification tracking.
    """

    @override
    def _assert_uniqueness(
        self, stored_events: Sequence[StreamEvent], **kwargs: Any
    ) -> None:
        super()._assert_uniqueness(stored_events, **kwargs)
        t: TrackingInfo | None = kwargs.get("tracking")
        if t:
            self._assert_tracking_uniqueness(t)

    @override
    def _update_table(
        self, stored_events: Sequence[StreamEvent], **kwargs: Any
    ) -> int | None:
        notification_ids = super()._update_table(stored_events, **kwargs)
        t: TrackingInfo | None = kwargs.get("tracking")
        if t:
            self._insert_tracking_info(t)
        return notification_ids


class POPOStreamsFactory(StreamsInfrastructureFactory[POPOTrackingRecorder]):
    """Infrastructure factory constructing in-memory stream-based recorders."""

    @override
    def aggregate_recorder(self, purpose: str = "events") -> POPOAggregateRecorder:
        return POPOAggregateRecorder()

    @override
    def application_recorder(self) -> POPOApplicationRecorder:
        application_recorder_topic = self.env.get(self.APPLICATION_RECORDER_TOPIC)
        if application_recorder_topic:
            application_recorder_class = resolve_topic(application_recorder_topic)
        else:
            application_recorder_class = POPOApplicationRecorder
        return application_recorder_class()

    @override
    def tracking_recorder(
        self, tracking_recorder_class: type[POPOTrackingRecorder] | None = None
    ) -> POPOTrackingRecorder:
        if tracking_recorder_class is None:
            tracking_recorder_topic = self.env.get(self.TRACKING_RECORDER_TOPIC)
            if tracking_recorder_topic:
                tracking_recorder_class = resolve_topic(tracking_recorder_topic)
            else:
                tracking_recorder_class = POPOTrackingRecorder
        assert tracking_recorder_class is not None
        assert issubclass(
            tracking_recorder_class, POPOTrackingRecorder
        ), tracking_recorder_class
        return tracking_recorder_class()

    @override
    def process_recorder(self) -> POPOProcessRecorder:
        process_recorder_topic = self.env.get(self.PROCESS_RECORDER_TOPIC)
        if process_recorder_topic:
            process_recorder_class = resolve_topic(process_recorder_topic)
        else:
            process_recorder_class = POPOProcessRecorder
        return process_recorder_class()

    @override
    def close(self) -> None:
        pass


class POPODcbRecorder(AbstractDcbRecorder, POPOTrackingRecorder):
    """
    Thread-safe in-memory `~eventsourcing.persistence.dcb.AbstractDcbRecorder`
    implementation.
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
    ) -> SimpleDcbReadResponse:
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
        tracking: TrackingInfo | None = None,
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
                self._insert_tracking_info(tracking)
            if events:
                sequenced_events = (
                    DcbSequencedEvent(
                        position=next(self.position_sequence),
                        event=deepcopy(event),
                    )
                    for event in events
                )
                self.events.extend(sequenced_events)
                position = self.events[-1].position
            else:
                position = 0
        if position:
            self._notify_listeners()
        return position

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
    ) -> POPODcbSubscription:
        return POPODcbSubscription(self, query=query, after=after)

    def listen(self, event: Event) -> None:
        with self._database_lock:
            self._listeners.add(event)

    def unlisten(self, event: Event) -> None:
        with self._database_lock, contextlib.suppress(KeyError):
            self._listeners.remove(event)

    def _notify_listeners(self) -> None:
        with self._database_lock:
            listeners = list(self._listeners)
        for listener in listeners:
            listener.set()


class POPODcbSubscription(DcbListenNotifySubscription[POPODcbRecorder]):
    """In-memory push subscription for a `POPODcbRecorder`."""

    def __init__(
        self,
        recorder: POPODcbRecorder,
        query: DcbQuery | None = None,
        after: int | None = None,
    ) -> None:
        assert isinstance(recorder, POPODcbRecorder)
        super().__init__(recorder=recorder, query=query, after=after)

    @override
    def _listen(self) -> None:
        self._recorder.listen(self._has_been_notified)

    @override
    def stop(self) -> None:
        super().stop()
        self._recorder.unlisten(self._has_been_notified)


class POPODcbFactory(DcbInfrastructureFactory):
    """Infrastructure factory constructing in-memory DCB recorders."""

    @override
    def dcb_recorder(self) -> POPODcbRecorder:
        return POPODcbRecorder()

    @override
    def close(self) -> None:
        pass
