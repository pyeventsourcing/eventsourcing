from __future__ import annotations

import traceback
import zlib
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Event, Thread, get_ident
from time import sleep
from timeit import timeit
from typing import TYPE_CHECKING, Any, ClassVar, cast, override
from unittest import TestCase
from uuid import uuid4

from eventsourcing import dataclasses
from eventsourcing.cipher import AESCipher
from eventsourcing.common import Environment
from eventsourcing.compressor import ZlibCompressor
from eventsourcing.domain import (
    Streamed,
    Tagged,
)
from eventsourcing.errors import CancelledByUserError, IntegrityError
from eventsourcing.persistence.common import (
    AbstractCipher,
    AbstractCompressor,
    AbstractMapper,
    AbstractTrackingRecorder,
    AbstractTranscoder,
    TrackingInfo,
)
from eventsourcing.persistence.dcb import TaggedDecisionMapper
from eventsourcing.persistence.streams import (
    AbstractAggregateRecorder,
    AbstractApplicationRecorder,
    AbstractProcessRecorder,
    Notification,
    StreamedDecisionMapper,
    StreamEvent,
    StreamsInfrastructureFactory,
)
from eventsourcing.timestamp import datetime_now_with_tzinfo
from eventsourcing.utils import get_topic

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence


class RecorderTestCase(TestCase, ABC):
    recorder_supports_idempotent_appends: ClassVar[bool] = False
    INITIAL_VERSION = 1

    def new_stream_id(self) -> str:
        return str(uuid4())

    def assert_events_eq(
        self,
        events1: Sequence[StreamEvent],
        events2: Sequence[StreamEvent],
    ) -> None:
        self.assertEqual(len(events1), len(events2))
        for i in range(len(events1)):
            self.assert_event_eq(events1[i], events2[i])

    def assert_event_eq(self, event1: StreamEvent, event2: StreamEvent) -> None:
        self.assertEqual(event1.stream_id, event2.stream_id)
        self.assertEqual(event1.stream_position, event2.stream_position)
        self.assertEqual(event1.topic, event2.topic)
        self.assertEqual(event1.state, event2.state)
        self.assertEqual(event1.metadata, event2.metadata)
        self.assertEqual(event1.event_id, event2.event_id)


class AggregateRecorderTestCase(RecorderTestCase, ABC):

    @abstractmethod
    def create_recorder(self) -> AbstractAggregateRecorder:
        """"""

    def test_insert_and_select(self) -> None:
        # Construct the recorder.
        recorder = self.create_recorder()

        # Check we can call insert_events() with an empty list.
        notification_id = recorder.insert_events([])
        self.assertEqual(notification_id, None)

        # Select stored events, expect empty list.
        stream_id1 = self.new_stream_id()
        self.assert_events_eq(
            recorder.select_events(stream_id1, desc=True, limit=1),
            [],
        )

        # Write a stored event.
        event1 = StreamEvent(
            stream_id=stream_id1,
            stream_position=self.INITIAL_VERSION,
            topic="topic1",
            state=b"state1",
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )
        notification_id = recorder.insert_events([event1])
        self.assertEqual(notification_id, None)

        # Select stored events, expect list of one.
        self.assert_events_eq(recorder.select_events(stream_id1), [event1])

        if self.recorder_supports_idempotent_appends:
            # Check get record conflict doesn't error when we attempt to store it again.
            recorder.insert_events([event1])
        else:
            # Check get record conflict error when we attempt to store it again.
            with self.assertRaises(IntegrityError):
                recorder.insert_events([event1])

        # Check writing of events is atomic.
        event2 = StreamEvent(
            stream_id=stream_id1,
            stream_position=self.INITIAL_VERSION + 1,
            topic="topic2",
            state=b"state2",
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )
        with self.assertRaises(IntegrityError):
            recorder.insert_events([event1, event2])

        with self.assertRaises(IntegrityError):
            recorder.insert_events([event2, event2])

        # Check still only have one record.
        self.assert_events_eq(recorder.select_events(stream_id1), [event1])

        # Check can write two events together.
        event3 = StreamEvent(
            stream_id=stream_id1,
            stream_position=self.INITIAL_VERSION + 2,
            topic="topic3",
            state=b"state3",
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )
        notification_id = recorder.insert_events([event2, event3])
        self.assertEqual(notification_id, None)

        # Check we got what was written.
        self.assert_events_eq(
            recorder.select_events(stream_id1),
            [event1, event2, event3],
        )

        # Check we can get the last one recorded (used to get last snapshot).
        self.assert_events_eq(
            recorder.select_events(stream_id1, desc=True, limit=1),
            [event3],
        )

        # Check we can get the last one before a particular version.
        self.assert_events_eq(
            recorder.select_events(
                stream_id1, lte=self.INITIAL_VERSION + 1, desc=True, limit=1
            ),
            [event2],
        )

        # Check we can get events between versions (historical state with snapshot).
        self.assert_events_eq(
            recorder.select_events(
                stream_id1, gt=self.INITIAL_VERSION, lte=self.INITIAL_VERSION + 1
            ),
            [event2],
        )

        # Check aggregate sequences are distinguished.
        stream_id2 = self.new_stream_id()
        self.assertEqual(recorder.select_events(stream_id2), [])

        # Write a stored event in a different sequence.
        event4 = StreamEvent(
            stream_id=stream_id2,
            stream_position=0,
            topic="topic4",
            state=b"state4",
            event_id=uuid4(),
        )
        recorder.insert_events([event4])
        self.assert_events_eq(recorder.select_events(stream_id2), [event4])

    def test_performance(self) -> None:
        # Construct the recorder.
        recorder = self.create_recorder()

        def insert() -> None:
            stream_id = self.new_stream_id()

            event = StreamEvent(
                stream_id=stream_id,
                stream_position=self.INITIAL_VERSION,
                topic="topic1",
                state=b"state1",
                event_id=uuid4(),
            )
            recorder.insert_events([event])

        # Warm up.
        number = 10
        timeit(insert, number=number)

        number = 100
        duration = timeit(insert, number=number)
        print(
            self,
            f"\n{1000000 * duration / number:.1f} μs per insert, "
            f"{number / duration:.0f} inserts per second",
        )


class ApplicationRecorderTestCase[TApplicationRecorder: AbstractApplicationRecorder](
    RecorderTestCase, ABC
):
    EXPECT_CONTIGUOUS_NOTIFICATION_IDS = True
    recorder_supports_idempotent_appends: ClassVar[bool] = False

    @abstractmethod
    def create_recorder(self) -> TApplicationRecorder:
        """"""

    def test_insert_select(self) -> None:
        # Construct the recorder.
        recorder = self.create_recorder()

        initial_notification_id = recorder.head()

        # Check notifications methods work when there aren't any.
        start = initial_notification_id or 0
        self.assertEqual(
            len(recorder.select_notifications(start=start + 1, limit=3)), 0
        )
        self.assertEqual(
            len(
                recorder.select_notifications(
                    start=initial_notification_id, limit=3, topics=["topic999"]
                )
            ),
            0,
        )

        self.assertEqual(recorder.head(), initial_notification_id)

        # Write two stored events.
        stream_id1 = self.new_stream_id()
        stream_id2 = self.new_stream_id()

        stored_event1 = StreamEvent(
            stream_id=stream_id1,
            stream_position=self.INITIAL_VERSION,
            topic="topic1",
            state=b"state1",
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )
        stored_event2 = StreamEvent(
            stream_id=stream_id1,
            stream_position=self.INITIAL_VERSION + 1,
            topic="topic2",
            state=b"state2",
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )

        notification_id = recorder.insert_events([stored_event1, stored_event2])
        self.assertEqual(notification_id, start + 2)

        # Store a third event.
        stored_event3 = StreamEvent(
            stream_id=stream_id2,
            stream_position=self.INITIAL_VERSION,
            topic="topic3",
            state=b"state3",
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )
        notification_id = recorder.insert_events([stored_event3])
        self.assertEqual(notification_id, start + 3)

        stored_events1 = recorder.select_events(stream_id1)
        stored_events2 = recorder.select_events(stream_id2)

        # Check we got what was written.
        self.assertEqual(len(stored_events1), 2)
        self.assertEqual(len(stored_events2), 1)
        self.assert_events_eq(stored_events1, [stored_event1, stored_event2])
        self.assert_events_eq(stored_events2, [stored_event3])

        if self.recorder_supports_idempotent_appends:
            # Check get record conflict doesn't error if attempt to store it again.
            recorder.insert_events([stored_event3])
        else:
            # Check get record conflict error if attempt to store it again.
            with self.assertRaises(IntegrityError):
                recorder.insert_events([stored_event3])

        notifications = recorder.select_notifications(start=start + 1, limit=10)
        self.assertEqual(len(notifications), 3)
        self.assertEqual(notifications[0].id, start + 1)
        self.assertEqual(notifications[1].id, start + 2)
        self.assertEqual(notifications[2].id, start + 3)
        self.assert_event_eq(stored_event1, notifications[0])
        self.assert_event_eq(stored_event2, notifications[1])
        self.assert_event_eq(stored_event3, notifications[2])

        notifications = recorder.select_notifications(
            start=start + 1, stop=start + 2, limit=10
        )
        self.assertEqual(len(notifications), 2)
        self.assertEqual(notifications[0].id, start + 1)
        self.assertEqual(notifications[1].id, start + 2)
        self.assert_event_eq(stored_event1, notifications[0])
        self.assert_event_eq(stored_event2, notifications[1])

        notifications = recorder.select_notifications(
            start=start + 1, limit=10, inclusive_of_start=False
        )
        self.assertEqual(len(notifications), 2)
        self.assertEqual(notifications[0].id, start + 2)
        self.assertEqual(notifications[1].id, start + 3)
        self.assert_event_eq(stored_event2, notifications[0])
        self.assert_event_eq(stored_event3, notifications[1])

        notifications = recorder.select_notifications(
            start=start + 2, limit=10, inclusive_of_start=False
        )
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 3)
        self.assert_event_eq(stored_event3, notifications[0])

        notifications = recorder.select_notifications(
            start=start + 1, limit=10, topics=["topic1", "topic2", "topic3"]
        )
        self.assertEqual(len(notifications), 3)
        self.assertEqual(notifications[0].id, start + 1)
        self.assertEqual(notifications[1].id, start + 2)
        self.assertEqual(notifications[2].id, start + 3)
        self.assert_event_eq(stored_event1, notifications[0])
        self.assert_event_eq(stored_event2, notifications[1])
        self.assert_event_eq(stored_event3, notifications[2])

        notifications = recorder.select_notifications(start + 1, 10, topics=["topic1"])
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 1)
        self.assert_event_eq(stored_event1, notifications[0])

        notifications = recorder.select_notifications(start + 1, 3, topics=["topic2"])
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 2)
        self.assert_event_eq(stored_event2, notifications[0])

        notifications = recorder.select_notifications(start + 1, 3, topics=["topic3"])
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 3)
        self.assert_event_eq(stored_event3, notifications[0])

        notifications = recorder.select_notifications(
            start + 1, 3, topics=["topic1", "topic3"]
        )
        self.assertEqual(len(notifications), 2)
        self.assertEqual(notifications[0].id, start + 1)
        self.assertEqual(notifications[1].id, start + 3)
        self.assert_event_eq(stored_event1, notifications[0])
        self.assert_event_eq(stored_event3, notifications[1])

        self.assertEqual(recorder.head(), start + 3)

        # Check limit is working
        notifications = recorder.select_notifications(start + 1, 1)
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 1)

        notifications = recorder.select_notifications(start + 2, 1)
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 2)

        notifications = recorder.select_notifications(
            start + 1, 1, inclusive_of_start=False
        )
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 2)

        notifications = recorder.select_notifications(start + 2, 2)
        self.assertEqual(len(notifications), 2)
        self.assertEqual(notifications[0].id, start + 2)
        self.assertEqual(notifications[1].id, start + 3)

        notifications = recorder.select_notifications(start + 3, 1)
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 3)

        notifications = recorder.select_notifications(
            start + 3, 1, inclusive_of_start=False
        )
        self.assertEqual(len(notifications), 0)

        notifications = recorder.select_notifications(start=start + 2, limit=10, stop=2)
        self.assertEqual(len(notifications), 1)
        self.assertEqual(notifications[0].id, start + 2)

        notifications = recorder.select_notifications(
            start=start + 1, limit=10, stop=start + 2
        )
        self.assertEqual(len(notifications), 2, len(notifications))
        self.assertEqual(notifications[0].id, start + 1)
        self.assertEqual(notifications[1].id, start + 2)

        notifications = recorder.select_notifications(
            start=start + 1, limit=10, stop=start + 2, inclusive_of_start=False
        )
        self.assertEqual(len(notifications), 1, len(notifications))
        self.assertEqual(notifications[0].id, start + 2)

        # Stop without start.
        # - prepare by identifying a position to stop
        preparation = recorder.select_notifications(start=None, limit=3)
        self.assertEqual(len(preparation), 3)
        stop = preparation[1].id
        notifications = recorder.select_notifications(start=None, stop=stop, limit=3)
        self.assertEqual(len(notifications), 2)
        self.assertEqual(notifications[1].id, stop)

    def test_performance(self) -> None:
        # Construct the recorder.
        recorder = self.create_recorder()

        def insert() -> None:
            stream_id = self.new_stream_id()

            event = StreamEvent(
                stream_id=stream_id,
                stream_position=self.INITIAL_VERSION,
                topic="topic1",
                state=b"state1",
                event_id=uuid4(),
            )
            recorder.insert_events([event])

        # Warm up.
        number = 10
        timeit(insert, number=number)

        number = 100
        duration = timeit(insert, number=number)
        print(
            self,
            f"\n{1000000 * duration / number:.1f} μs per insert, "
            f"{number / duration:.0f} inserts per second",
        )

    def test_concurrent_no_conflicts(self, initial_position: int = 0) -> None:
        print(self)

        recorder = self.create_recorder()

        errors_happened = Event()
        errors: list[Exception] = []

        counts = {}
        threads: dict[int, int] = {}
        durations: dict[int, float] = {}

        num_writers = 10
        num_writes_per_writer = 100
        num_events_per_write = 100
        reader_sleep = 0.0001
        writer_sleep = 0.0001

        def insert_events() -> None:
            thread_id = get_ident()
            if thread_id not in threads:
                threads[thread_id] = len(threads)
            if thread_id not in counts:
                counts[thread_id] = 0
            if thread_id not in durations:
                durations[thread_id] = 0

            # thread_num = threads[thread_id]
            # count = counts[thread_id]

            stream_id = self.new_stream_id()
            events = [
                StreamEvent(
                    stream_id=stream_id,
                    stream_position=i,
                    topic="topic",
                    state=b"state",
                    event_id=uuid4(),
                )
                for i in range(num_events_per_write)
            ]
            started = datetime_now_with_tzinfo()
            # print(f"Thread {thread_num} write beginning #{count + 1}")
            try:
                recorder.insert_events(events)

            except Exception as e:  # pragma: no cover
                if errors:
                    return
                ended = datetime_now_with_tzinfo()
                duration = (ended - started).total_seconds()
                print(f"Error after starting {duration}", e)
                errors.append(e)
            else:
                ended = datetime_now_with_tzinfo()
                duration = (ended - started).total_seconds()
                counts[thread_id] += 1
                durations[thread_id] = max(durations[thread_id], duration)
                sleep(writer_sleep)

        stop_reading = Event()

        def read_continuously() -> None:
            while not stop_reading.is_set():
                try:
                    recorder.select_notifications(
                        start=initial_position, limit=10, inclusive_of_start=False
                    )
                except Exception as e:  # pragma: no cover
                    errors.append(e)
                    return
                # else:
                sleep(reader_sleep)

        reader_thread1 = Thread(target=read_continuously)
        reader_thread1.start()

        reader_thread2 = Thread(target=read_continuously)
        reader_thread2.start()

        with ThreadPoolExecutor(max_workers=num_writers) as executor:
            futures = []
            for _ in range(num_writes_per_writer):
                if errors:  # pragma: no cover
                    break
                future = executor.submit(insert_events)
                futures.append(future)
            for future in futures:
                if errors:  # pragma: no cover
                    break
                try:
                    future.result()
                except Exception as e:  # pragma: no cover
                    errors.append(e)
                    break

        stop_reading.set()

        if errors:  # pragma: no cover
            raise errors[0]

        for thread_id, thread_num in threads.items():
            count = counts[thread_id]
            duration = durations[thread_id]
            print(f"Thread {thread_num} wrote {count} times (max dur {duration})")
        self.assertFalse(errors_happened.is_set())

    def test_concurrent_throughput(self) -> None:
        print(self)

        recorder = self.create_recorder()

        errors_happened = Event()

        # Match this to the batch page size in postgres insert for max throughput.
        num_events_per_job = 50
        num_jobs = 10
        num_workers = 4

        def insert_events() -> None:
            stream_id = self.new_stream_id()
            events = [
                StreamEvent(
                    stream_id=stream_id,
                    stream_position=i,
                    topic="topic",
                    state=b"state",
                    event_id=uuid4(),
                )
                for i in range(num_events_per_job)
            ]

            try:
                recorder.insert_events(events)

            except Exception:  # pragma: no cover
                errors_happened.set()
                tb = traceback.format_exc()
                print(tb)

        # Warm up.
        with ThreadPoolExecutor(max_workers=num_workers) as executor:
            futures = []
            for _ in range(num_workers):
                future = executor.submit(insert_events)
                futures.append(future)
            for future in futures:
                future.result()

        # Run.
        with ThreadPoolExecutor(max_workers=num_workers) as executor:
            started = datetime_now_with_tzinfo()
            futures = []
            for _ in range(num_jobs):
                future = executor.submit(insert_events)
                futures.append(future)
            for future in futures:
                future.result()

        self.assertFalse(errors_happened.is_set(), "There were errors (see above)")
        ended = datetime_now_with_tzinfo()
        rate = num_jobs * num_events_per_job / (ended - started).total_seconds()
        print(f"Rate: {rate:.0f} inserts per second")

    def optional_test_insert_subscribe(self, initial_position: int = 0) -> None:

        recorder = self.create_recorder()

        # Get the max notification ID.
        head1 = recorder.head()

        # Write two stored events.
        stream_id1 = self.new_stream_id()
        stream_id2 = self.new_stream_id()

        event1 = StreamEvent(
            stream_id=stream_id1,
            stream_position=self.INITIAL_VERSION,
            topic="topic1",
            state=b"state1",
            event_id=uuid4(),
        )
        event2 = StreamEvent(
            stream_id=stream_id1,
            stream_position=self.INITIAL_VERSION + 1,
            topic="topic2",
            state=b"state2",
            event_id=uuid4(),
        )

        notification_ids = recorder.insert_events([event1, event2])
        if self.EXPECT_CONTIGUOUS_NOTIFICATION_IDS:
            self.assertEqual(notification_ids, 2 + initial_position)

        # Get the max notification ID.
        head2 = recorder.head()

        # Start a subscription with default value for 'start'.
        with recorder.subscribe(after=initial_position) as subscription:

            # Receive events from the subscription.
            for _ in subscription:
                break

        # Start a subscription with None value for 'start'.
        with recorder.subscribe(after=initial_position) as subscription:

            # Receive events from the subscription.
            for _ in subscription:
                break

        # Start a subscription with int value for 'start'.
        with recorder.subscribe(after=head1) as subscription:

            # Receive events from the subscription.
            notifications: list[Notification] = []
            for notification in subscription:
                notifications.append(notification)
                if len(notifications) == 2:
                    break

            # Check the events we received are the ones that were written.
            self.assertEqual(event1.stream_id, notifications[0].stream_id)
            self.assertEqual(event1.stream_position, notifications[0].stream_position)
            self.assertEqual(event2.stream_id, notifications[1].stream_id)
            self.assertEqual(event2.stream_position, notifications[1].stream_position)
            if self.EXPECT_CONTIGUOUS_NOTIFICATION_IDS:
                self.assertEqual(1 + initial_position, notifications[0].id)
                self.assertEqual(2 + initial_position, notifications[1].id)

            # Store a third event.
            event3 = StreamEvent(
                stream_id=stream_id2,
                stream_position=self.INITIAL_VERSION,
                topic="topic3",
                state=b"state3",
                event_id=uuid4(),
            )
            notification_ids = recorder.insert_events([event3])
            if self.EXPECT_CONTIGUOUS_NOTIFICATION_IDS:
                self.assertEqual(notification_ids, 3 + initial_position)

            # Receive events from the subscription.
            for notification in subscription:
                notifications.append(notification)
                if len(notifications) == 3:
                    break

            # Check the events we received are the ones that were written.
            self.assertEqual(event3.stream_id, notifications[2].stream_id)
            self.assertEqual(event3.stream_position, notifications[2].stream_position)
            if self.EXPECT_CONTIGUOUS_NOTIFICATION_IDS:
                self.assertEqual(3 + initial_position, notifications[2].id)

        # Start a subscription with int value for 'start'.
        with recorder.subscribe(after=head2) as subscription:

            # Receive events from the subscription.
            notifications = []
            for notification in subscription:
                notifications.append(notification)
                if len(notifications) == 1:
                    break

            # Check the events we received are the ones that were written.
            self.assertEqual(event3.stream_id, notifications[0].stream_id)

        # Start a subscription, call stop() during iteration.
        with (
            recorder.subscribe(after=initial_position) as subscription,
            self.assertRaises(CancelledByUserError),
        ):
            # Receive events from the subscription.
            for i, _ in enumerate(subscription):
                subscription.stop()
                # Shouldn't get here twice...
                self.assertLess(i, 1, "Got here twice")

        # Start a subscription, call stop() before iteration.
        subscription = recorder.subscribe(after=None)
        with subscription:
            subscription.stop()
            with self.assertRaises(CancelledByUserError):
                # Receive events from the subscription.
                for _ in subscription:
                    # Shouldn't get here...
                    self.fail("Got here")

        # Start a subscription, call stop() before entering context manager.
        subscription = recorder.subscribe(after=None)
        subscription.stop()
        with subscription, self.assertRaises(CancelledByUserError):
            # Receive events from the subscription.
            for _ in subscription:
                # Shouldn't get here...
                self.fail("Got here")

        # Start a subscription with topics.
        subscription = recorder.subscribe(after=None, topics=["topic3"])
        with subscription:
            for notification in subscription:
                self.assertEqual(notification.topic, "topic3")
                if (
                    notification.stream_id == event3.stream_id
                    and notification.stream_position == event3.stream_position
                ):
                    break

    def close_db_connection(self, *args: Any) -> None:
        """"""


class TrackingRecorderTestCase(TestCase, ABC):
    @abstractmethod
    def create_recorder(self) -> AbstractTrackingRecorder:
        """"""

    def test_insert_tracking_info(self) -> None:
        tracking_recorder = self.create_recorder()

        # Construct tracking objects.
        tracking1 = TrackingInfo("upstream1", 21)
        tracking2 = TrackingInfo("upstream1", 22)
        tracking3 = TrackingInfo("upstream2", 21)

        # Insert tracking objects.
        tracking_recorder.insert_tracking_info(tracking=tracking1)
        tracking_recorder.insert_tracking_info(tracking=tracking2)
        tracking_recorder.insert_tracking_info(tracking=tracking3)

        # Fail to insert same tracking object twice.
        with self.assertRaises(IntegrityError):
            tracking_recorder.insert_tracking_info(tracking=tracking1)
        with self.assertRaises(IntegrityError):
            tracking_recorder.insert_tracking_info(tracking=tracking2)
        with self.assertRaises(IntegrityError):
            tracking_recorder.insert_tracking_info(tracking=tracking3)

        # Get max tracking ID.
        self.assertEqual(tracking_recorder.max_tracked_position("upstream1"), 22)
        self.assertEqual(tracking_recorder.max_tracked_position("upstream2"), 21)
        self.assertIsNone(tracking_recorder.max_tracked_position("upstream3"))

        # Check if an event notification has been processed.
        self.assertTrue(tracking_recorder.has_tracked_position("upstream1", None))
        self.assertTrue(tracking_recorder.has_tracked_position("upstream1", 20))
        self.assertTrue(tracking_recorder.has_tracked_position("upstream1", 21))
        self.assertTrue(tracking_recorder.has_tracked_position("upstream1", 22))
        self.assertFalse(tracking_recorder.has_tracked_position("upstream1", 23))

        self.assertTrue(tracking_recorder.has_tracked_position("upstream2", None))
        self.assertTrue(tracking_recorder.has_tracked_position("upstream2", 20))
        self.assertTrue(tracking_recorder.has_tracked_position("upstream2", 21))
        self.assertFalse(tracking_recorder.has_tracked_position("upstream2", 22))

        self.assertTrue(tracking_recorder.has_tracked_position("upstream2", None))
        self.assertFalse(tracking_recorder.has_tracked_position("upstream2", 22))

        # Construct more tracking objects.
        tracking4 = TrackingInfo("upstream1", 23)
        tracking5 = TrackingInfo("upstream1", 24)

        tracking_recorder.insert_tracking_info(tracking5)

        # Can't fill in the gap.
        with self.assertRaises(IntegrityError):
            tracking_recorder.insert_tracking_info(tracking4)

        self.assertTrue(tracking_recorder.has_tracked_position("upstream1", 23))

    def test_wait(self) -> None:
        tracking_recorder = self.create_recorder()

        tracking_recorder.wait_for_tracked_position("upstream1", None)

        with self.assertRaises(TimeoutError):
            tracking_recorder.wait_for_tracked_position("upstream1", 21, timeout=0.1)

        tracking1 = TrackingInfo(position=21, context_name="upstream1")
        tracking_recorder.insert_tracking_info(tracking=tracking1)
        tracking_recorder.wait_for_tracked_position("upstream1", None)
        tracking_recorder.wait_for_tracked_position("upstream1", 10)
        tracking_recorder.wait_for_tracked_position("upstream1", 21)
        with self.assertRaises(TimeoutError):
            tracking_recorder.wait_for_tracked_position("upstream1", 22, timeout=0.1)
        with self.assertRaises(CancelledByUserError):
            interrupt = Event()
            interrupt.set()
            tracking_recorder.wait_for_tracked_position(
                "upstream1", 22, interrupt=interrupt
            )


class ProcessRecorderTestCase(RecorderTestCase, ABC):
    @abstractmethod
    def create_recorder(self) -> AbstractProcessRecorder:
        """"""

    def test_insert_select(self) -> None:
        # Construct the recorder.
        recorder = self.create_recorder()

        # Get current position.
        self.assertIsNone(recorder.max_tracked_position("upstream_app"))

        # Write two stored events.
        stream_id1 = self.new_stream_id()
        stream_id2 = self.new_stream_id()

        event1 = StreamEvent(
            stream_id=stream_id1,
            stream_position=1,
            topic="topic1",
            state=b"state1",
            event_id=uuid4(),
        )
        event2 = StreamEvent(
            stream_id=stream_id1,
            stream_position=2,
            topic="topic2",
            state=b"state2",
            event_id=uuid4(),
        )
        event3 = StreamEvent(
            stream_id=stream_id2,
            stream_position=1,
            topic="topic3",
            state=b"state3",
            event_id=uuid4(),
        )
        event4 = StreamEvent(
            stream_id=stream_id2,
            stream_position=2,
            topic="topic4",
            state=b"state4",
            event_id=uuid4(),
        )
        tracking1 = TrackingInfo(
            context_name="upstream_app",
            position=1,
        )
        tracking2 = TrackingInfo(
            context_name="upstream_app",
            position=2,
        )

        # Insert two events with tracking info.
        recorder.insert_events(
            stored_events=[
                event1,
                event2,
            ],
            tracking=tracking1,
        )

        # Check get record conflict error if attempt to store same event again.
        with self.assertRaises(IntegrityError):
            recorder.insert_events(
                stored_events=[event2],
                tracking=tracking2,
            )

        # Get current position.
        self.assertEqual(
            recorder.max_tracked_position("upstream_app"),
            1,
        )

        # Check can't insert third event with same tracking info.
        with self.assertRaises(IntegrityError):
            recorder.insert_events(
                stored_events=[event3],
                tracking=tracking1,
            )

        # Get current position.
        self.assertEqual(
            recorder.max_tracked_position("upstream_app"),
            1,
        )

        # Insert third event with different tracking info.
        recorder.insert_events(
            stored_events=[event3],
            tracking=tracking2,
        )

        # Get current position.
        self.assertEqual(
            recorder.max_tracked_position("upstream_app"),
            2,
        )

        # Insert fourth event without tracking info.
        recorder.insert_events(
            stored_events=[event4],
        )

        # Get current position.
        self.assertEqual(
            recorder.max_tracked_position("upstream_app"),
            2,
        )

    def test_has_tracked_position(self) -> None:
        # Construct the recorder.
        recorder = self.create_recorder()

        self.assertTrue(recorder.has_tracked_position("upstream_app", None))
        self.assertFalse(recorder.has_tracked_position("upstream_app", 1))
        self.assertFalse(recorder.has_tracked_position("upstream_app", 2))
        self.assertFalse(recorder.has_tracked_position("upstream_app", 3))
        self.assertFalse(recorder.has_tracked_position("upstream_app", 4))

        tracking1 = TrackingInfo(
            context_name="upstream_app",
            position=1,
        )
        tracking3 = TrackingInfo(
            context_name="upstream_app",
            position=3,
        )

        recorder.insert_events(
            stored_events=[],
            tracking=tracking1,
        )

        self.assertTrue(recorder.has_tracked_position("upstream_app", 1))
        self.assertFalse(recorder.has_tracked_position("upstream_app", 2))
        self.assertFalse(recorder.has_tracked_position("upstream_app", 3))
        self.assertFalse(recorder.has_tracked_position("upstream_app", 4))

        recorder.insert_events(
            stored_events=[],
            tracking=tracking3,
        )

        self.assertTrue(recorder.has_tracked_position("upstream_app", 1))
        self.assertTrue(recorder.has_tracked_position("upstream_app", 2))
        self.assertTrue(recorder.has_tracked_position("upstream_app", 3))
        self.assertFalse(recorder.has_tracked_position("upstream_app", 4))

    def test_raises_when_lower_inserted_later(self) -> None:
        # Construct the recorder.
        recorder = self.create_recorder()

        tracking1 = TrackingInfo(
            context_name="upstream_app",
            position=1,
        )
        tracking2 = TrackingInfo(
            context_name="upstream_app",
            position=2,
        )

        # Insert tracking info.
        recorder.insert_events(
            stored_events=[],
            tracking=tracking2,
        )

        # Get current position.
        self.assertEqual(
            recorder.max_tracked_position("upstream_app"),
            2,
        )

        # Insert tracking info.
        with self.assertRaises(IntegrityError):
            recorder.insert_events(
                stored_events=[],
                tracking=tracking1,
            )

        # Get current position.
        self.assertEqual(
            recorder.max_tracked_position("upstream_app"),
            2,
        )

    def test_performance(self) -> None:
        # Construct the recorder.
        recorder = self.create_recorder()

        number = 100

        notification_ids = iter(range(1, number + 1))

        def insert_events() -> None:
            stream_id = self.new_stream_id()

            event = StreamEvent(
                stream_id=stream_id,
                stream_position=0,
                topic="topic1",
                state=b"state1",
                event_id=uuid4(),
            )
            tracking1 = TrackingInfo(
                context_name="upstream_app",
                position=next(notification_ids),
            )

            recorder.insert_events(
                stored_events=[
                    event,
                ],
                tracking=tracking1,
            )

        duration = timeit(insert_events, number=number)
        print(
            f"\n{self}",
            f"{1000000 * duration / number:.1f} μs per insert, "
            f"{number / duration:.0f} inserts per second",
        )


class NonInterleavingNotificationIDsBaseCase(RecorderTestCase, ABC):
    insert_num = 1000

    def test(self) -> None:
        recorder = self.create_recorder()

        head = recorder.head()

        race_started = Event()

        originator1_id = self.new_stream_id()
        originator2_id = self.new_stream_id()

        stack1 = self.create_stack(originator1_id)
        stack2 = self.create_stack(originator2_id)

        errors = []

        def insert_stack(stack: Sequence[StreamEvent]) -> None:
            try:
                race_started.wait()
                recorder.insert_events(stack)
            except Exception as e:
                errors.append(e)

        thread1 = Thread(target=insert_stack, args=(stack1,), daemon=True)
        thread2 = Thread(target=insert_stack, args=(stack2,), daemon=True)

        thread1.start()
        thread2.start()

        race_started.set()

        thread1.join()
        thread2.join()

        if errors:
            raise errors[0]

        # sleep(1)  # Added to make eventsourcing-axon tests work.
        notifications = recorder.select_notifications(
            start=head,
            limit=2 * self.insert_num,
            inclusive_of_start=False,
        )
        ids_for_sequence1 = [
            e.id for e in notifications if e.stream_id == originator1_id
        ]
        ids_for_sequence2 = [
            e.id for e in notifications if e.stream_id == originator2_id
        ]
        self.assertEqual(self.insert_num, len(ids_for_sequence1))
        self.assertEqual(self.insert_num, len(ids_for_sequence2))

        max_id_for_sequence1 = max(ids_for_sequence1)
        max_id_for_sequence2 = max(ids_for_sequence2)
        min_id_for_sequence1 = min(ids_for_sequence1)
        min_id_for_sequence2 = min(ids_for_sequence2)

        if max_id_for_sequence1 > min_id_for_sequence2:
            self.assertGreater(min_id_for_sequence1, max_id_for_sequence2)
        else:
            self.assertGreater(min_id_for_sequence2, max_id_for_sequence1)

    def create_stack(self, stream_id: str) -> Sequence[StreamEvent]:
        return [
            StreamEvent(
                stream_id=stream_id,
                stream_position=i,
                topic="non-interleaving-test-event",
                state=b"{}",
                event_id=uuid4(),
            )
            for i in range(self.insert_num)
        ]

    @abstractmethod
    def create_recorder(self) -> AbstractApplicationRecorder:
        pass


class InfrastructureFactoryTestCase[TFactory: StreamsInfrastructureFactory[Any]](
    ABC, TestCase
):
    env: Environment

    @abstractmethod
    def expected_factory_class(self) -> type[TFactory]:
        pass

    @abstractmethod
    def expected_aggregate_recorder_class(self) -> type[AbstractAggregateRecorder]:
        pass

    @abstractmethod
    def expected_application_recorder_class(self) -> type[AbstractApplicationRecorder]:
        pass

    @abstractmethod
    def expected_tracking_recorder_class(self) -> type[AbstractTrackingRecorder]:
        pass

    @abstractmethod
    def application_recorder_subclass(self) -> type[AbstractApplicationRecorder]:
        pass

    @abstractmethod
    def tracking_recorder_subclass(self) -> type[AbstractTrackingRecorder]:
        pass

    @abstractmethod
    def process_recorder_subclass(self) -> type[AbstractProcessRecorder]:
        pass

    @abstractmethod
    def expected_process_recorder_class(self) -> type[AbstractProcessRecorder]:
        pass

    @override
    def setUp(self) -> None:
        self.factory = cast(TFactory, StreamsInfrastructureFactory.construct(self.env))
        self.assertIsInstance(self.factory, self.expected_factory_class())
        self.transcoder = dataclasses.Transcoder()
        # self.transcoder = LegacyJSONTranscoder()
        # self.transcoder.register(UUIDAsHex())
        # self.transcoder.register(DecimalAsStr())
        # self.transcoder.register(DatetimeAsISO())

    @override
    def tearDown(self) -> None:
        self.factory.close()

    def test_mapper(self) -> None:
        # Want to construct:
        #  - application recorder
        #  - snapshot recorder
        #  - mapper
        #  - event store
        #  - snapshot store

        # Want to make configurable:
        #  - cipher (and cipher key)
        #  - compressor
        #  - application recorder class (and db uri, and session)
        #  - snapshot recorder class (and db uri, and session)

        # Common environment:
        #  - factory topic
        #  - cipher topic
        #  - cipher key
        #  - compressor topic

        # POPO environment:

        # SQLite environment:
        #  - database topic
        #  - table name for stored events
        #  - table name for snapshots

        # Create mapper.

        mapper = self.factory.mapper(
            transcoder=self.transcoder,
        )
        self.assertIsInstance(mapper, AbstractMapper)
        self.assertIsNone(mapper.cipher)
        self.assertIsNone(mapper.compressor)

        class MapperSubclass(StreamedDecisionMapper[dataclasses.Decision]):
            pass

        mapper = self.factory.mapper(
            transcoder=self.transcoder,
            mapper_class=MapperSubclass,
        )
        self.assertIsInstance(mapper, MapperSubclass)
        self.assertIsNone(mapper.cipher)
        self.assertIsNone(mapper.compressor)

    def test_mapper_with_compressor(self) -> None:
        # Create mapper with compressor class as topic.
        self.env[self.factory.COMPRESSOR_TOPIC] = get_topic(ZlibCompressor)
        mapper = self.factory.mapper(transcoder=self.transcoder)
        self.assertIsInstance(mapper, AbstractMapper)
        self.assertIsInstance(mapper.compressor, ZlibCompressor)
        self.assertIsNone(mapper.cipher)

        # Create mapper with compressor module as topic.
        self.env[self.factory.COMPRESSOR_TOPIC] = "zlib"
        mapper = self.factory.mapper(transcoder=self.transcoder)
        self.assertIsInstance(mapper, AbstractMapper)
        self.assertEqual(mapper.compressor, zlib)
        self.assertIsNone(mapper.cipher)

    def test_mapper_with_cipher(self) -> None:
        # Check cipher needs a key.
        self.env[self.factory.CIPHER_TOPIC] = get_topic(AESCipher)

        with self.assertRaises(EnvironmentError):
            self.factory.mapper(transcoder=self.transcoder)

        # Check setting key but no topic defers to AES.
        del self.env[self.factory.CIPHER_TOPIC]

        cipher_key = AESCipher.create_key(16)
        self.env[AESCipher.CIPHER_KEY] = cipher_key

        # Create mapper with cipher.
        mapper = self.factory.mapper(transcoder=self.transcoder)
        self.assertIsInstance(mapper, AbstractMapper)
        self.assertIsNotNone(mapper.cipher)
        self.assertIsNone(mapper.compressor)

    def test_mapper_with_cipher_and_compressor(
        self,
    ) -> None:
        # Create mapper with cipher and compressor.
        self.env[self.factory.COMPRESSOR_TOPIC] = get_topic(ZlibCompressor)

        self.env[self.factory.CIPHER_TOPIC] = get_topic(AESCipher)
        cipher_key = AESCipher.create_key(16)
        self.env[AESCipher.CIPHER_KEY] = cipher_key

        mapper = self.factory.mapper(transcoder=self.transcoder)
        self.assertIsInstance(mapper, AbstractMapper)
        self.assertIsNotNone(mapper.cipher)
        self.assertIsNotNone(mapper.compressor)

    def test_mapper_with_wrong_cipher_key(self) -> None:
        self.env.name = "App1"
        self.env[self.factory.CIPHER_TOPIC] = get_topic(AESCipher)
        cipher_key1 = AESCipher.create_key(16)
        cipher_key2 = AESCipher.create_key(16)
        self.env["APP1_" + AESCipher.CIPHER_KEY] = cipher_key1
        self.env["APP2_" + AESCipher.CIPHER_KEY] = cipher_key2

        mapper1 = self.factory.mapper(
            transcoder=self.transcoder,
        )

        domain_event = Streamed(
            stream_id=str(uuid4()),
            stream_position=1,
            decision=dataclasses.Decision(),
        )
        stored_event = mapper1.to_storage(domain_event)
        copy = mapper1.to_domain(stored_event)
        self.assertEqual(domain_event.stream_id, copy.stream_id)

        self.env.name = "App2"
        mapper2 = self.factory.mapper(
            transcoder=self.transcoder,
        )
        # This should fail because the infrastructure factory
        # should read different cipher keys from the environment.
        with self.assertRaises(ValueError):
            mapper2.to_domain(stored_event)

    def test_is_snapshotting_enabled(self) -> None:
        self.assertFalse(self.factory.is_snapshotting_enabled())
        self.factory.env[self.factory.IS_SNAPSHOTTING_ENABLED] = "t"
        self.assertTrue(self.factory.is_snapshotting_enabled())

    def test_create_aggregate_recorder(self) -> None:
        recorder = self.factory.aggregate_recorder()
        self.assertEqual(type(recorder), self.expected_aggregate_recorder_class())

        self.assertIsInstance(recorder, AbstractAggregateRecorder)

        # Exercise code path where table is not created.
        self.env["CREATE_TABLE"] = "f"
        recorder = self.factory.aggregate_recorder()
        self.assertEqual(type(recorder), self.expected_aggregate_recorder_class())

    def test_create_application_recorder(self) -> None:
        recorder = self.factory.application_recorder()
        self.assertEqual(type(recorder), self.expected_application_recorder_class())
        self.assertIsInstance(recorder, AbstractApplicationRecorder)

        # Exercise code path where table is not created.
        self.env["CREATE_TABLE"] = "f"
        recorder = self.factory.application_recorder()
        self.assertEqual(type(recorder), self.expected_application_recorder_class())

        # Exercise code path where application recorder class is specified as topic.
        subclass = self.application_recorder_subclass()
        self.factory.env[self.factory.APPLICATION_RECORDER_TOPIC] = get_topic(subclass)
        recorder = self.factory.application_recorder()
        self.assertEqual(type(recorder), subclass)

    def test_create_tracking_recorder(self) -> None:
        recorder = self.factory.tracking_recorder()
        self.assertEqual(type(recorder), self.expected_tracking_recorder_class())
        self.assertIsInstance(recorder, AbstractTrackingRecorder)

        # Exercise code path where table is not created.
        self.env["CREATE_TABLE"] = "f"
        recorder = self.factory.tracking_recorder()
        self.assertEqual(type(recorder), self.expected_tracking_recorder_class())

        # Exercise code path where tracking recorder class is specified as arg.
        subclass = self.tracking_recorder_subclass()
        recorder = self.factory.tracking_recorder(subclass)
        self.assertEqual(type(recorder), subclass)

        # Exercise code path where tracking recorder class is specified as topic.
        self.factory.env[self.factory.TRACKING_RECORDER_TOPIC] = get_topic(subclass)
        recorder = self.factory.tracking_recorder()
        self.assertEqual(type(recorder), subclass)

    def test_create_process_recorder(self) -> None:
        recorder = self.factory.process_recorder()
        self.assertEqual(type(recorder), self.expected_process_recorder_class())
        self.assertIsInstance(recorder, AbstractProcessRecorder)

        # Exercise code path where table is not created.
        self.env["CREATE_TABLE"] = "f"
        recorder = self.factory.process_recorder()
        self.assertEqual(type(recorder), self.expected_process_recorder_class())

        # Exercise code path where process recorder class is specified as topic.
        subclass = self.process_recorder_subclass()
        self.factory.env[self.factory.PROCESS_RECORDER_TOPIC] = get_topic(subclass)
        recorder = self.factory.process_recorder()
        self.assertEqual(type(recorder), subclass)

    def test_factory_as_context_manager(self) -> None:
        with self.factory as factory:
            self.assertIs(self.factory, factory)


def tmpfile_uris() -> Iterator[str]:
    tmp_files = []
    ram_disk_path = Path("/Volumes/RAM DISK/")
    prefix: str | None = None
    if ram_disk_path.exists():
        prefix = str(ram_disk_path)
    while True:
        with NamedTemporaryFile(
            prefix=prefix,
            suffix="_eventsourcing_test.db",
        ) as tmp_file:
            tmp_files.append(tmp_file)
            yield "file:" + tmp_file.name


class TranscoderTestCase[T](TestCase, ABC):
    def test_round_trip(self) -> None:
        transcoder = self.construct_transcoder()
        original = self.construct_decision()
        encoded = transcoder.encode(original)
        copy = transcoder.decode(encoded, type(original))
        self.check_copy(original, copy)

    @abstractmethod
    def construct_transcoder(self) -> AbstractTranscoder[Any]:
        raise NotImplementedError

    @abstractmethod
    def construct_decision(self) -> T:
        raise NotImplementedError

    @abstractmethod
    def check_copy(self, original: T, copy: T) -> None:
        raise NotImplementedError


class TaggedDecisionMapperTestCase[TDecision](TestCase, ABC):
    transcoder_class: ClassVar[type[AbstractTranscoder[Any]]]

    def _test_tagged_event_mapper(self) -> None:
        event = Tagged(
            tags=["tag1", "tag2"],
            decision=self.construct_decision(),
        )

        mapper = self.construct_mapper()
        dcb_event = mapper.to_storage(event)
        self.assertEqual(dcb_event.tags, event.tags)
        self.assertEqual(dcb_event.event_id, event.event_id)
        self.assertEqual(dcb_event.metadata, event.metadata)

        copy = mapper.to_domain(dcb_event)
        self.assertEqual(type(copy), Tagged)
        self.assertEqual(copy.tags, event.tags)
        self.assertEqual(copy.decision, event.decision)
        self.assertEqual(copy.event_id, event.event_id)
        self.assertEqual(copy.metadata, event.metadata)

        # With compressor
        zlib_compressor = ZlibCompressor()
        mapper = self.construct_mapper(compressor=zlib_compressor)
        dcb_event = mapper.to_storage(event)
        self.assertEqual(dcb_event.tags, event.tags)
        self.assertEqual(dcb_event.event_id, event.event_id)
        self.assertEqual(dcb_event.metadata, event.metadata)

        copy = mapper.to_domain(dcb_event)
        self.assertEqual(type(copy), Tagged)
        self.assertEqual(copy.tags, event.tags)
        self.assertEqual(copy.decision, event.decision)
        self.assertEqual(copy.event_id, event.event_id)
        self.assertEqual(copy.metadata, event.metadata)

        # With cipher
        aes_cipher = AESCipher(
            Environment("", {"CIPHER_KEY": AESCipher.create_key(32)})
        )
        mapper = self.construct_mapper(cipher=aes_cipher)
        dcb_event = mapper.to_storage(event)
        self.assertEqual(dcb_event.tags, event.tags)
        self.assertEqual(dcb_event.event_id, event.event_id)
        self.assertEqual(dcb_event.metadata, event.metadata)

        copy = mapper.to_domain(dcb_event)
        self.assertEqual(type(copy), Tagged)
        self.assertEqual(copy.tags, event.tags)
        self.assertEqual(copy.decision, event.decision)
        self.assertEqual(copy.event_id, event.event_id)
        self.assertEqual(copy.metadata, event.metadata)

        # With compressor and cipher
        mapper = self.construct_mapper(compressor=zlib_compressor, cipher=aes_cipher)
        dcb_event = mapper.to_storage(event)
        self.assertEqual(dcb_event.tags, event.tags)
        self.assertEqual(dcb_event.event_id, event.event_id)
        self.assertEqual(dcb_event.metadata, event.metadata)

        copy = mapper.to_domain(dcb_event)
        self.assertEqual(type(copy), Tagged)
        self.assertEqual(copy.tags, event.tags)
        self.assertEqual(copy.decision, event.decision)
        self.assertEqual(copy.event_id, event.event_id)
        self.assertEqual(copy.metadata, event.metadata)

    @abstractmethod
    def construct_decision(self) -> TDecision:
        pass

    def construct_mapper(
        self,
        compressor: AbstractCompressor | None = None,
        cipher: AbstractCipher | None = None,
    ) -> TaggedDecisionMapper[Any]:
        return TaggedDecisionMapper(
            transcoder=self.transcoder_class(),
            compressor=compressor,
            cipher=cipher,
        )


class StreamEventMapperTestCase[TDecision](TestCase, ABC):
    transcoder_class: ClassVar[type[AbstractTranscoder[Any]]]

    def _test_aggregate_event_mapper(self) -> None:
        event = Streamed(
            stream_id=str(uuid4()),
            stream_position=10,
            decision=self.construct_decision(),
        )

        mapper = self.construct_mapper()
        stored_event = mapper.to_storage(event)
        self.assertEqual(stored_event.stream_id, event.stream_id)
        self.assertEqual(stored_event.stream_position, event.stream_position)
        self.assertEqual(stored_event.event_id, event.event_id)
        self.assertEqual(stored_event.metadata, event.metadata)

        copy = mapper.to_domain(stored_event)
        self.assertEqual(type(copy), Streamed)
        self.assertEqual(copy.stream_id, event.stream_id)
        self.assertEqual(copy.stream_position, event.stream_position)
        self.assertEqual(copy.decision, event.decision)
        self.assertEqual(copy.event_id, event.event_id)
        self.assertEqual(copy.metadata, event.metadata)

        # With compressor
        zlib_compressor = ZlibCompressor()
        mapper = self.construct_mapper(compressor=zlib_compressor)
        stored_event = mapper.to_storage(event)
        self.assertEqual(stored_event.stream_id, event.stream_id)
        self.assertEqual(stored_event.stream_position, event.stream_position)
        self.assertEqual(stored_event.event_id, event.event_id)
        self.assertEqual(stored_event.metadata, event.metadata)

        copy = mapper.to_domain(stored_event)
        self.assertEqual(type(copy), Streamed)
        self.assertEqual(copy.stream_id, event.stream_id)
        self.assertEqual(copy.stream_position, event.stream_position)
        self.assertEqual(copy.decision, event.decision)
        self.assertEqual(copy.event_id, event.event_id)
        self.assertEqual(copy.metadata, event.metadata)

        # With cipher
        aes_cipher = AESCipher(
            Environment("", {"CIPHER_KEY": AESCipher.create_key(32)})
        )
        mapper = self.construct_mapper(cipher=aes_cipher)
        stored_event = mapper.to_storage(event)
        self.assertEqual(stored_event.stream_id, event.stream_id)
        self.assertEqual(stored_event.stream_position, event.stream_position)
        self.assertEqual(stored_event.event_id, event.event_id)
        self.assertEqual(stored_event.metadata, event.metadata)

        copy = mapper.to_domain(stored_event)
        self.assertEqual(type(copy), Streamed)
        self.assertEqual(copy.stream_id, event.stream_id)
        self.assertEqual(copy.stream_position, event.stream_position)
        self.assertEqual(copy.decision, event.decision)
        self.assertEqual(copy.event_id, event.event_id)
        self.assertEqual(copy.metadata, event.metadata)

        # With compressor and cipher
        mapper = self.construct_mapper(compressor=zlib_compressor, cipher=aes_cipher)
        stored_event = mapper.to_storage(event)
        self.assertEqual(stored_event.stream_id, event.stream_id)
        self.assertEqual(stored_event.stream_position, event.stream_position)
        self.assertEqual(stored_event.event_id, event.event_id)
        self.assertEqual(stored_event.metadata, event.metadata)

        copy = mapper.to_domain(stored_event)
        self.assertEqual(type(copy), Streamed)
        self.assertEqual(copy.stream_id, event.stream_id)
        self.assertEqual(copy.stream_position, event.stream_position)
        self.assertEqual(copy.decision, event.decision)
        self.assertEqual(copy.event_id, event.event_id)
        self.assertEqual(copy.metadata, event.metadata)

    @abstractmethod
    def construct_decision(self) -> TDecision:
        pass

    def construct_mapper(
        self,
        compressor: AbstractCompressor | None = None,
        cipher: AbstractCipher | None = None,
    ) -> StreamedDecisionMapper[Any]:
        return StreamedDecisionMapper(
            transcoder=self.transcoder_class(),
            compressor=compressor,
            cipher=cipher,
        )
