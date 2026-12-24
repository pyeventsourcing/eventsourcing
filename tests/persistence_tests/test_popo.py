from __future__ import annotations

from concurrent.futures.thread import ThreadPoolExecutor
from typing import TYPE_CHECKING, override
from uuid import uuid4

from eventsourcing.common import Environment
from eventsourcing.dataclasses import Transcoder
from eventsourcing.persistence.streams import (
    AbstractAggregateRecorder,
    AbstractApplicationRecorder,
    AbstractProcessRecorder,
    StreamedDecisionMapper,
    StreamEvent,
)
from eventsourcing.popo import (
    POPOAggregateRecorder,
    POPOApplicationRecorder,
    POPOProcessRecorder,
    POPOStreamsFactory,
    POPOTrackingRecorder,
)
from eventsourcing.tests.persistence import (
    AggregateRecorderTestCase,
    ApplicationRecorderTestCase,
    InfrastructureFactoryTestCase,
    ProcessRecorderTestCase,
    TrackingRecorderTestCase,
)
from eventsourcing.timestamp import datetime_now_with_tzinfo
from eventsourcing.utils import get_topic

if TYPE_CHECKING:
    from eventsourcing.persistence.common import AbstractTrackingRecorder


class TestPOPOAggregateRecorder(AggregateRecorderTestCase):
    @override
    def create_recorder(self) -> AbstractAggregateRecorder:
        return POPOAggregateRecorder()


class TestPOPOApplicationRecorder(ApplicationRecorderTestCase[POPOApplicationRecorder]):
    @override
    def create_recorder(self) -> POPOApplicationRecorder:
        return POPOApplicationRecorder()

    @override
    def test_insert_select(self) -> None:
        super().test_insert_select()

        # Check select_notifications() does not use negative indexes.

        # Construct the recorder.
        recorder = self.create_recorder()

        # Write two stored events.
        stored_event1 = StreamEvent(
            stream_id=str(uuid4()),
            stream_position=self.INITIAL_VERSION,
            topic="topic1",
            state=b"state1",
            event_id=uuid4(),
        )
        stored_event2 = StreamEvent(
            stream_id=str(uuid4()),
            stream_position=self.INITIAL_VERSION,
            topic="topic2",
            state=b"state2",
            event_id=uuid4(),
        )
        recorder.insert_events([stored_event1, stored_event2])

        # This was returning 3.
        self.assertEqual(len(recorder.select_notifications(0, 10)), 2)

        # This was returning 4.
        self.assertEqual(len(recorder.select_notifications(-1, 10)), 2)

    def test_insert_subscribe(self) -> None:
        super().optional_test_insert_subscribe()

    def test_subscribe_concurrent_reading_and_writing(self) -> None:
        recorder = self.create_recorder()

        num_batches = 20
        batch_size = 100
        num_events = num_batches * batch_size

        def read(last_notification_id: int | None) -> None:
            start = datetime_now_with_tzinfo()
            with recorder.subscribe(last_notification_id) as subscription:
                for i, notification in enumerate(subscription):
                    # print("Read", i+1, "notifications")
                    last_notification_id = notification.id
                    if i + 1 == num_events:
                        break
            duration = datetime_now_with_tzinfo() - start
            print(
                "Finished reading",
                num_events,
                "events in",
                duration.total_seconds(),
                "seconds",
            )

        def write() -> None:
            start = datetime_now_with_tzinfo()
            for _ in range(num_batches):
                events = []
                for _ in range(batch_size):
                    stored_event = StreamEvent(
                        stream_id=str(uuid4()),
                        stream_position=self.INITIAL_VERSION,
                        topic="topic1",
                        state=b"state1",
                        event_id=uuid4(),
                    )
                    events.append(stored_event)
                recorder.insert_events(events)
                # print("Wrote", i + 1, "notifications")
            duration = datetime_now_with_tzinfo() - start
            print(
                "Finished writing",
                num_events,
                "events in",
                duration.total_seconds(),
                "seconds",
            )

        thread_pool = ThreadPoolExecutor(max_workers=2)

        print("Concurrent...")
        # Get the max notification ID (for the subscription).
        last_notification_id = recorder.head()
        write_job = thread_pool.submit(write)
        read_job = thread_pool.submit(read, last_notification_id)
        write_job.result()
        read_job.result()

        print("Sequential...")
        last_notification_id = recorder.head()
        assert isinstance(last_notification_id, int)  # Should be int by now.
        write_job = thread_pool.submit(write)
        write_job.result()
        read_job = thread_pool.submit(read, last_notification_id)
        read_job.result()

        thread_pool.shutdown()

    @override
    def test_concurrent_throughput(self) -> None:
        super().test_concurrent_throughput()


class TestPOPOTrackingRecorder(TrackingRecorderTestCase):
    @override
    def create_recorder(self) -> AbstractTrackingRecorder:
        return POPOTrackingRecorder()

    @override
    def test_wait(self) -> None:
        super().test_wait()

    @override
    def test_insert_tracking_info(self) -> None:
        super().test_insert_tracking_info()


class TestPOPOProcessRecorder(ProcessRecorderTestCase):
    @override
    def create_recorder(self) -> AbstractProcessRecorder:
        return POPOProcessRecorder()

    @override
    def test_performance(self) -> None:
        super().test_performance()


class TestPOPOInfrastructureFactory(InfrastructureFactoryTestCase[POPOStreamsFactory]):
    @override
    def setUp(self) -> None:
        self.env = Environment("TestCase")
        self.env[POPOStreamsFactory.MAPPER_TOPIC] = get_topic(StreamedDecisionMapper)
        self.env[POPOStreamsFactory.TRANSCODER_TOPIC] = get_topic(Transcoder)

        super().setUp()

    @override
    def expected_factory_class(self) -> type[POPOStreamsFactory]:
        return POPOStreamsFactory

    @override
    def expected_aggregate_recorder_class(self) -> type[AbstractAggregateRecorder]:
        return POPOAggregateRecorder

    @override
    def expected_application_recorder_class(self) -> type[AbstractApplicationRecorder]:
        return POPOApplicationRecorder

    @override
    def expected_tracking_recorder_class(self) -> type[AbstractTrackingRecorder]:
        return POPOTrackingRecorder

    class POPOApplicationRecorderSubclass(POPOApplicationRecorder):
        pass

    class POPOTrackingRecorderSubclass(POPOTrackingRecorder):
        pass

    class POPOProcessRecorderSubclass(POPOProcessRecorder):
        pass

    @override
    def application_recorder_subclass(self) -> type[AbstractApplicationRecorder]:
        return self.POPOApplicationRecorderSubclass

    @override
    def tracking_recorder_subclass(self) -> type[AbstractTrackingRecorder]:
        return self.POPOTrackingRecorderSubclass

    @override
    def process_recorder_subclass(self) -> type[AbstractProcessRecorder]:
        return self.POPOProcessRecorderSubclass

    @override
    def expected_process_recorder_class(self) -> type[AbstractProcessRecorder]:
        return POPOProcessRecorder


del AggregateRecorderTestCase
del ApplicationRecorderTestCase
del TrackingRecorderTestCase
del ProcessRecorderTestCase
del InfrastructureFactoryTestCase
