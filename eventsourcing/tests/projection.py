from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, assert_never, override
from unittest import TestCase
from uuid import NAMESPACE_URL, uuid4, uuid5

from eventsourcing import CancelledByUserError
from eventsourcing.decorator import triggers
from eventsourcing.domain import GenericEnvelope, GenericPerspective
from eventsourcing.errors import IntegrityError, NotFoundError
from eventsourcing.metadata import set_metadata
from eventsourcing.msgspec import (
    Aggregate,
    AggregatesApplication,
    DcbApplication,
    Decision,
    DownstreamAggregatesPolicy,
    DownstreamDcbPolicy,
    EnduringObject,
)
from eventsourcing.persistence.common import AbstractTrackingRecorder, TrackingInfo
from eventsourcing.popo import POPOTrackingRecorder
from eventsourcing.projection import ReadModelPolicy
from eventsourcing.types import EnvelopeProtocol
from eventsourcing.utils import get_topic

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from eventsourcing.application import ProcessingEvent
    from eventsourcing.types import StreamedProtocol, TaggedProtocol


class StudentAnalyticsReadModel(AbstractTrackingRecorder):
    @abstractmethod
    def get_student_registered_counter(self) -> int:
        pass

    @abstractmethod
    def get_student_name_changed_counter(self) -> int:
        pass

    @abstractmethod
    def incr_student_registered_counter(self, tracking: TrackingInfo) -> None:
        pass

    @abstractmethod
    def incr_student_name_changed_counter(self, tracking: TrackingInfo) -> None:
        pass


class TestStudentAnalyticsReadModel(TestCase):
    def construct_read_model(self) -> StudentAnalyticsReadModel:
        return StudentAnalyticsReadModelWithPOPO()

    def test(self) -> None:
        # Construct read model object.
        r = self.construct_read_model()

        # Check the read model object is a tracking recorder.
        self.assertIsInstance(r, AbstractTrackingRecorder)

        # Check the read model has processed no events.
        self.assertIsNone(r.max_tracked_position("upstream"))

        # Check the event counters are zero.
        self.assertEqual(r.get_student_registered_counter(), 0)
        self.assertEqual(r.get_student_name_changed_counter(), 0)

        # Increment the "created" event counter.
        r.incr_student_registered_counter(TrackingInfo("upstream", 1))

        # Check the counted number of events.
        self.assertEqual(r.get_student_registered_counter(), 1)
        self.assertEqual(r.get_student_name_changed_counter(), 0)

        # Increment the subsequent event counter.
        r.incr_student_name_changed_counter(TrackingInfo("upstream", 2))

        # Check the counted number of events.
        self.assertEqual(r.get_student_registered_counter(), 1)
        self.assertEqual(r.get_student_name_changed_counter(), 1)

        # Increment the subsequent event counter again.
        r.incr_student_name_changed_counter(TrackingInfo("upstream", 3))

        # Check the counted number of events.
        self.assertEqual(r.get_student_registered_counter(), 1)
        self.assertEqual(r.get_student_name_changed_counter(), 2)

        # Check the tracking objects have been recorded.
        self.assertEqual(r.max_tracked_position("upstream"), 3)

        # Check the tracking objects are recorded uniquely and atomically.
        with self.assertRaises(IntegrityError):
            r.incr_student_registered_counter(TrackingInfo("upstream", 3))

        # Check the counted number of events.
        self.assertEqual(r.get_student_registered_counter(), 1)

        with self.assertRaises(IntegrityError):
            r.incr_student_name_changed_counter(TrackingInfo("upstream", 3))

        # Check the counted number of events.
        self.assertEqual(r.get_student_name_changed_counter(), 2)

        # Check the wait() method returns normally when
        # we wait for a position that has been recorded.
        r.wait_for_tracked_position("upstream", 3)

        # Check the wait() method raises a TimeoutError when
        # we wait for a postion that has not been recorded.
        with self.assertRaises(TimeoutError):
            r.wait_for_tracked_position("upstream", 4, timeout=0.5)


class StudentAnalyticsReadModelWithPOPO(
    POPOTrackingRecorder, StudentAnalyticsReadModel
):
    def __init__(self) -> None:
        super().__init__()
        self._created_event_counter = 0
        self._subsequent_event_counter = 0

    @override
    def get_student_registered_counter(self) -> int:
        return self._created_event_counter

    @override
    def get_student_name_changed_counter(self) -> int:
        return self._subsequent_event_counter

    @override
    def incr_student_registered_counter(self, tracking: TrackingInfo) -> None:
        with self._database_lock:
            self._assert_tracking_uniqueness(tracking)
            self._insert_tracking_info(tracking)
            self._created_event_counter += 1

    @override
    def incr_student_name_changed_counter(self, tracking: TrackingInfo) -> None:
        with self._database_lock:
            self._assert_tracking_uniqueness(tracking)
            self._insert_tracking_info(tracking)
            self._subsequent_event_counter += 1


class SpannerThrownError(Exception):
    pass


class SpannerThrown(Decision):
    student_id: str


class StudentRegistered(Decision):
    student_id: str


class StudentNameChanged(Decision):
    student_id: str


class StudentAggregate(Aggregate):
    @triggers(StudentRegistered)
    def __init__(self, student_id: str) -> None:
        pass

    @staticmethod
    def create_id(student_id: str) -> str:
        return student_id

    @triggers(StudentNameChanged)
    def change_name(self) -> None:
        pass

    @override
    def trigger_event[**P](
        self,
        decision_cls: Callable[P, Decision],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        if "student_id" not in kwargs:
            kwargs["student_id"] = self.id
        super().trigger_event(decision_cls, *args, **kwargs)


# Define a perspective.
class StudentEntity(EnduringObject):
    continuity_id_name = "student_id"

    @triggers(StudentRegistered)
    def __init__(self) -> None:
        pass

    @triggers(StudentNameChanged)
    def change_name(self) -> None:
        pass


class StudentAnalyticsReadModelPolicy(
    ReadModelPolicy[GenericEnvelope[Decision], StudentAnalyticsReadModel]
):
    default_context_name = "eventcounters"
    topics: ClassVar[Sequence[str]] = (
        get_topic(StudentRegistered),
        get_topic(StudentNameChanged),
        get_topic(SpannerThrown),
    )

    @override
    def process_event(
        self, envelope: GenericEnvelope[Decision], tracking: TrackingInfo
    ) -> None:
        match envelope.decision:
            case StudentRegistered():
                self.read_model.incr_student_registered_counter(tracking)
            case StudentNameChanged():
                self.read_model.incr_student_name_changed_counter(tracking)
            case SpannerThrown():
                msg = "This is a deliberate bug"
                raise SpannerThrownError(msg)
            case _:
                self.read_model.insert_tracking_info(tracking)


class TestCaseWithEnv(TestCase):
    @override
    def setUp(self) -> None:
        super().setUp()
        self.env = self.build_env()

    def build_env(self) -> dict[str, str]:
        return {}


class ProcessorTestCase(TestCaseWithEnv):
    @override
    def setUp(self) -> None:
        super().setUp()
        self.processor_name = "policy-" + str(uuid4())


class TestAggregatesToReadModel(ProcessorTestCase):
    read_model_class: type[StudentAnalyticsReadModel] = (
        StudentAnalyticsReadModelWithPOPO
    )

    def test_event_counters_projection_default_processor_name(self) -> None:
        # With default processor name.
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            policy.process(upstream) as processor,
        ):
            self.assertEqual(processor.name, upstream.environment.name)

            # Write some events.
            student = StudentAggregate(student_id=str(uuid4()))
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            processor.wait_for(position=position, timeout=10)

    def test_event_counters_projection_no_error(self) -> None:
        # With unique processor name.
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):
            self.assertEqual(processor.name, self.processor_name)
            self.assertIs(upstream, upstream)
            self.assertIs(processor.downstream, policy.read_model)

            # Write some events.
            student = StudentAggregate(student_id=str(uuid4()))
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            processor.wait_for(position=position, timeout=10)

            # Query the read model.
            self.assertEqual(policy.read_model.get_student_registered_counter(), 1)
            self.assertEqual(policy.read_model.get_student_name_changed_counter(), 2)

            # Write some more events.
            student = StudentAggregate(student_id=str(uuid4()))
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            processor.wait_for(position=position, timeout=100)

            # Query the read model.
            self.assertEqual(policy.read_model.get_student_registered_counter(), 2)
            self.assertEqual(policy.read_model.get_student_name_changed_counter(), 4)

    def test_waiting_raises_timeout_error(self) -> None:
        # When run_forever times out and raises TimeoutError,
        # then context manager exits quietly.
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
            self.assertRaises(TimeoutError),
        ):
            self.assertFalse(processor.has_been_stopped)
            try:
                processor.run_forever(timeout=0.2)
            finally:
                self.assertTrue(processor.has_been_stopped)

        # When run_forever times out and raises TimeoutError,
        # then context manager exits quietly.
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
            self.assertRaises(TimeoutError),
        ):
            self.assertFalse(processor.has_been_stopped)
            try:
                head = upstream.recorder.head() or 0
                processor.wait_for(head + 1, timeout=0.2)
            finally:
                self.assertFalse(processor.has_been_stopped)

    def test_waiting_after_processing_error_raises_processing_error(self) -> None:
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):

            # Write some events.
            student = StudentAggregate(student_id=str(uuid4()))
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            self.assertIsNotNone(position)
            processor.wait_for(position=position, timeout=100)

            # Trigger event that causes an expected processing error.
            student.trigger_event(SpannerThrown, student_id=student.id)
            position = upstream.save(student)

            # Wait for the position, should get the expected error.
            self.assertIsNotNone(position)
            with self.assertRaises(SpannerThrownError):
                processor.wait_for(position)

            # Run forever should raise the same error again.
            with self.assertRaises(SpannerThrownError):
                processor.run_forever()

        # Context manager does not swallow unhandled processing error
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            self.assertRaises(SpannerThrownError),
            policy.process(upstream, self.processor_name) as processor,
        ):
            # Write some events.
            student = StudentAggregate(student_id=str(uuid4()))
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            self.assertIsNotNone(position)
            processor.wait_for(position=position, timeout=100)

            # Trigger event that causes an expected processing error.
            student.trigger_event(SpannerThrown, student_id=student.id)
            position = upstream.save(student)
            # Wait for the position (never gets there, instead raises expected error).
            processor.wait_for(position)

        # Context manager raises uncaught processing error
        # - needs to run long enough for error to happen but not
        #   use the waiting methods that will raise, so we could
        #   sleep, but will wait for the internal stopped event...
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            self.assertRaises(SpannerThrownError),
            policy.process(upstream, self.processor_name) as processor,
        ):
            # Write some events.
            student = StudentAggregate(student_id=str(uuid4()))
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            self.assertIsNotNone(position)
            processor.wait_for(position=position, timeout=100)

            # Trigger event that causes an expected processing error.
            student.trigger_event(SpannerThrown, student_id=student.id)
            upstream.save(student)
            # Wait long enough for the error to occur (without calling a wait method).
            # sleep(1)  # we can just wait on '_has_been_stopped'...
            processor._has_been_stopped.wait()

    def test_waiting_when_stopped_raises_cancelled_by_user_error(self) -> None:
        # Context manager exits quietly when cancelled error has been handled.
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):

            # Stop processor.
            processor.stop()

            # Then run_forever raises CancelledByUserError
            with self.assertRaises(CancelledByUserError):
                processor.run_forever()
            # Then wait raises CancelledByUserError
            with self.assertRaises(CancelledByUserError):
                head = upstream.recorder.head() or 0
                processor.wait_for(head + 1)

        # Context manager raises CancelledByUserError
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            self.assertRaises(CancelledByUserError),
            policy.process(upstream, self.processor_name) as processor,
        ):
            # Stop the subscription somehow.
            processor._subscription.stop()
            # Wait for the processor to stop.
            processor._has_been_stopped.wait()

    def test_exit_stops_event_processor(self) -> None:
        with (
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):
            self.assertFalse(processor.has_been_stopped)
        self.assertTrue(processor.has_been_stopped)

    def test_exit_doesnt_suppress_error(self) -> None:
        class TestError(Exception):
            pass

        with (
            self.assertRaises(TestError),
            AggregatesApplication(env=self.env, context_name="upstream") as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
                context_name="downstream",
            ) as policy,
            policy.process(upstream, self.processor_name),
        ):
            raise TestError


class TestDcbToReadModel(ProcessorTestCase):
    read_model_class: type[StudentAnalyticsReadModel] = (
        StudentAnalyticsReadModelWithPOPO
    )

    def test_event_counters_projection_default_processor_name(self) -> None:
        # With default processor name.
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream) as processor,
        ):

            # Write some events.
            student = StudentEntity()
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            processor.wait_for(position, timeout=10)

    def test_event_counters_projection_no_error(self) -> None:
        # With unique processor name.
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):
            self.assertEqual(processor.name, self.processor_name)
            self.assertIs(upstream, upstream)
            self.assertIs(processor.downstream, policy.read_model)

            # Write some events.
            student = StudentEntity()
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            processor.wait_for(position, timeout=10)

            # Query the read model.
            self.assertEqual(policy.read_model.get_student_registered_counter(), 1)
            self.assertEqual(policy.read_model.get_student_name_changed_counter(), 2)

            # Write some more events.
            student = StudentEntity()
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            processor.wait_for(position)

            # Query the read model.
            self.assertEqual(policy.read_model.get_student_registered_counter(), 2)
            self.assertEqual(policy.read_model.get_student_name_changed_counter(), 4)

    def test_waiting_raises_timeout_error(self) -> None:
        # When run_forever times out and raises TimeoutError,
        # then context manager exits quietly.
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream) as processor,
            self.assertRaises(TimeoutError),
        ):
            self.assertFalse(processor.has_been_stopped)
            try:
                processor.run_forever(timeout=0.2)
            finally:
                self.assertTrue(processor.has_been_stopped)

        # When run_forever times out and raises TimeoutError,
        # then context manager exits quietly.
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream) as processor,
            self.assertRaises(TimeoutError),
        ):
            self.assertFalse(processor.has_been_stopped)
            try:
                head = upstream.recorder.head() or 0
                processor.wait_for(head + 1, timeout=0.2)
            finally:
                self.assertFalse(processor.has_been_stopped)

    def test_waiting_after_processing_error_raises_processing_error(self) -> None:
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):

            # Write some events.
            student = StudentEntity()
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            self.assertIsNotNone(position)
            processor.wait_for(position=position, timeout=100)

            # Trigger event that causes an expected processing error.
            student.trigger_event(SpannerThrown, student_id=student.id)
            position = upstream.save(student)

            # Wait for the position, should get the expected error.
            self.assertIsNotNone(position)
            with self.assertRaises(SpannerThrownError):
                processor.wait_for(position)

            # Run forever should raise the same error again.
            with self.assertRaises(SpannerThrownError):
                processor.run_forever()

        # Context manager does not swallow unhandled processing error
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            self.assertRaises(SpannerThrownError),
            policy.process(upstream, self.processor_name) as processor,
        ):
            # Write some events.
            student = StudentEntity()
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            self.assertIsNotNone(position)
            processor.wait_for(position=position, timeout=100)

            # Trigger event that causes an expected processing error.
            student.trigger_event(SpannerThrown, student_id=student.id)
            position = upstream.save(student)
            # Wait for the position (never gets there, instead raises expected error).
            processor.wait_for(position)

        # Context manager raises uncaught processing error
        # - needs to run long enough for error to happen but not
        #   use the waiting methods that will raise, so we could
        #   sleep, but will wait for the internal stopped event...
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            self.assertRaises(SpannerThrownError),
            policy.process(upstream, self.processor_name) as processor,
        ):
            # Write some events.
            student = StudentEntity()
            student.change_name()
            student.change_name()
            position = upstream.save(student)

            # Wait for the events to be processed.
            self.assertIsNotNone(position)
            processor.wait_for(position=position, timeout=100)

            # Trigger event that causes an expected processing error.
            student.trigger_event(SpannerThrown, student_id=student.id)
            upstream.save(student)
            # Wait long enough for the error to occur (without calling a wait method).
            # sleep(1)  # we can just wait on '_has_been_stopped'...
            processor._has_been_stopped.wait()

    def test_waiting_when_stopped_raises_cancelled_by_user_error(self) -> None:
        # Context manager exits quietly when cancelled error has been handled.
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):

            # Stop processor.
            processor.stop()

            # Then run_forever raises CancelledByUserError
            with self.assertRaises(CancelledByUserError):
                processor.run_forever()
            # Then wait raises CancelledByUserError
            with self.assertRaises(CancelledByUserError):
                head = upstream.recorder.head() or 0
                processor.wait_for(head + 1)

        # Context manager raises CancelledByUserError
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            self.assertRaises(CancelledByUserError),
            policy.process(upstream, self.processor_name) as processor,
        ):
            # Stop the subscription somehow.
            processor._subscription.stop()
            # Wait for the processor to stop.
            processor._has_been_stopped.wait()

    def test_exit_stops_event_processor(self) -> None:
        with (
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):
            self.assertFalse(processor.has_been_stopped)
        self.assertTrue(processor.has_been_stopped)

    def test_exit_doesnt_suppress_error(self) -> None:
        class TestError(Exception):
            pass

        with (
            self.assertRaises(TestError),
            DcbApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream, self.processor_name),
        ):
            raise TestError


class CounterAggregate(Aggregate):
    class Created(Decision):
        name: str

    class Incremented(Decision):
        pass

    @triggers(Created)
    def __init__(self, name: str) -> None:
        self.name = name
        self.count = 0

    @staticmethod
    def create_id(name: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"/counters/{name}"))

    @triggers(Incremented)
    def increment(self) -> None:
        self.count += 1


class EventCountingWithAggregates(DownstreamAggregatesPolicy[EnvelopeProtocol[Any]]):
    @override
    def policy(
        self,
        envelope: EnvelopeProtocol[Any],
        processing_event: ProcessingEvent[Decision],
    ) -> None:
        if isinstance(
            envelope.decision, (CounterAggregate.Created, CounterAggregate.Incremented)
        ):
            pass
        else:
            topic = get_topic(type(envelope.decision))
            try:
                counter_id = CounterAggregate.create_id(topic)
                counter = self.app.repository.get(counter_id, CounterAggregate)
            except NotFoundError:
                counter = CounterAggregate(name=topic)
            counter.increment()
            processing_event.save(counter)

    def get_count(self, domain_event_class: type[Any]) -> int:
        topic = get_topic(domain_event_class)
        counter_id = CounterAggregate.create_id(topic)
        try:
            counter = self.app.repository.get(counter_id, CounterAggregate)
        except NotFoundError:
            return 0
        return counter.count


class TestAggregatesToAggregates(ProcessorTestCase):
    def test_event_sourced_projection_separate_upstream_and_downstream(self) -> None:
        with (
            AggregatesApplication(env=self.env) as upstream,
            EventCountingWithAggregates.construct(env=self.env) as policy,
            policy.process(upstream, self.processor_name) as processor,
        ):
            self.assertEqual(processor.name, self.processor_name)
            self.assertIs(processor.upstream, upstream)
            self.assertIs(processor.downstream, policy)

            upstream_head = upstream.recorder.head()
            downstream_head = policy.app.recorder.head()

            def fresh_metadata() -> dict[str, str]:
                correlation_id = uuid4()
                return {
                    "correlation_id": str(correlation_id),
                    "causation_id": str(correlation_id),
                }

            with set_metadata(fresh_metadata()):
                student = StudentAggregate(student_id=str(uuid4()))
                position = upstream.save(student)

            processor.wait_for(position)
            self.assertEqual(1, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                student = StudentAggregate(student_id=str(uuid4()))
                position = upstream.save(student)

            processor.wait_for(position)
            self.assertEqual(2, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                student = StudentAggregate(student_id=str(uuid4()))
                position = upstream.save(student)

            processor.wait_for(position)
            self.assertEqual(3, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                aggregate = StudentAggregate(student_id=str(uuid4()))
                aggregate.change_name()
            position = upstream.save(aggregate)

            processor.wait_for(position)
            self.assertEqual(4, policy.get_count(StudentRegistered))
            self.assertEqual(1, policy.get_count(StudentNameChanged))

            # Check the correlation and causation IDs.
            original_events: dict[str, StreamedProtocol[Decision]] = {}
            for notification in processor.upstream.notification_log.select(
                start=upstream_head,
                limit=10,
                inclusive_of_start=False,
            ):
                domain_event = policy.app.mapper.to_domain(notification)
                self.assertEqual(
                    domain_event.metadata["correlation_id"],
                    domain_event.metadata["causation_id"],
                )
                original_events[str(domain_event.event_id)] = domain_event

            for notification in policy.app.notification_log.select(
                start=downstream_head,
                limit=10,
                inclusive_of_start=False,
            ):
                domain_event = policy.app.mapper.to_domain(notification)
                self.assertIn(domain_event.metadata["causation_id"], original_events)
                causal_event = original_events[domain_event.metadata["causation_id"]]
                self.assertEqual(
                    causal_event.metadata["correlation_id"],
                    domain_event.metadata["correlation_id"],
                )

    def test_event_sourced_projection_consume_own_events(self) -> None:
        with (
            EventCountingWithAggregates.construct(env=self.env) as policy,
            policy.process_self(self.processor_name) as processor,
        ):
            self.assertEqual(processor.name, self.processor_name)
            self.assertIs(processor.upstream, policy.app)
            self.assertIs(processor.downstream, policy)

            app = policy.app
            head = app.recorder.head()

            def fresh_metadata() -> dict[str, str]:
                correlation_id = uuid4()
                return {
                    "correlation_id": str(correlation_id),
                    "causation_id": str(correlation_id),
                }

            with set_metadata(fresh_metadata()):
                student = StudentAggregate(student_id=str(uuid4()))
                position = app.save(student)

            processor.wait_for(position)
            self.assertEqual(1, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                student = StudentAggregate(student_id=str(uuid4()))
                position = app.save(student)

            processor.wait_for(position)
            self.assertEqual(2, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                student = StudentAggregate(student_id=str(uuid4()))
                position = app.save(student)

            processor.wait_for(position)
            self.assertEqual(3, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                aggregate = StudentAggregate(student_id=str(uuid4()))
                aggregate.change_name()

            position = app.save(aggregate)

            processor.wait_for(position)
            self.assertEqual(4, policy.get_count(StudentRegistered))
            self.assertEqual(1, policy.get_count(StudentNameChanged))

            # Check the correlation and causation IDs.
            original_events: dict[str, StreamedProtocol[Decision]] = {}
            for notification in processor.upstream.notification_log.select(
                start=head,
                limit=10,
                inclusive_of_start=False,
            ):
                domain_event = policy.app.mapper.to_domain(notification)
                if isinstance(
                    domain_event.decision,
                    (CounterAggregate.Created, CounterAggregate.Incremented),
                ):
                    continue
                self.assertEqual(
                    domain_event.metadata["correlation_id"],
                    domain_event.metadata["causation_id"],
                )
                original_events[str(domain_event.event_id)] = domain_event

            for notification in policy.app.notification_log.select(
                start=head,
                limit=10,
                inclusive_of_start=False,
            ):
                domain_event = policy.app.mapper.to_domain(notification)
                if not isinstance(
                    domain_event.decision,
                    (CounterAggregate.Created, CounterAggregate.Incremented),
                ):
                    continue
                self.assertIn(domain_event.metadata["causation_id"], original_events)
                causal_event = original_events[domain_event.metadata["causation_id"]]
                self.assertEqual(
                    causal_event.metadata["correlation_id"],
                    domain_event.metadata["correlation_id"],
                )


class CounterEntity(EnduringObject, continuity_id_name="counter_id"):
    class Created(Decision):
        counter_id: str
        name: str

    class Incremented(Decision):
        counter_id: str

    @triggers(Created)
    def __init__(self, name: str) -> None:
        self.name = name
        self.count = 0

    @classmethod
    def create_id(cls, name: str) -> str:
        return str(uuid5(NAMESPACE_URL, f"/counters/{name}"))

    @triggers(Incremented)
    def increment(self) -> None:
        self.count += 1


type UpstreamTypes = (
    StudentRegistered
    | StudentNameChanged
    | CounterEntity.Created
    | CounterEntity.Incremented
)


class EventCountingWithDcb(DownstreamDcbPolicy[EnvelopeProtocol[UpstreamTypes]]):
    default_context_name: ClassVar[str] = "counters"

    def policy(
        self, envelope: EnvelopeProtocol[UpstreamTypes]
    ) -> GenericPerspective[Decision] | None:
        match decision := envelope.decision:
            case StudentRegistered() | StudentNameChanged():
                counter = self._get_counter(type(decision))
                counter.increment()
                return counter
            case CounterEntity.Created() | CounterEntity.Incremented():
                pass
            case _ as unreachable:
                assert_never(unreachable)
        return None

    def get_count(self, event_type: type[Any]) -> int:
        return self._get_counter(event_type).count

    def _get_counter(self, event_type: type[Any]) -> CounterEntity:
        counter_name = get_topic(event_type)
        try:
            counter_id = CounterEntity.create_id(counter_name)
            counter = self.app.repository.get(counter_id, CounterEntity)
        except NotFoundError:
            counter = CounterEntity(name=counter_name)
        return counter


class TestDcbToDcb(ProcessorTestCase):
    def test_event_sourced_projection_separate_upstream_and_downstream(self) -> None:
        # Construct the consumer.
        with (
            # Upstream DCB event-sourced application.
            DcbApplication(env=self.env, context_name="upstream") as upstream,
            # Downstream DCB event-sourced read model.
            EventCountingWithDcb.construct(
                env=self.env, context_name="downstream"
            ) as policy,
            # Event processor subscribes to upstream and feeds downstream.
            policy.process(upstream, self.processor_name) as processor,
        ):
            self.assertEqual(processor.name, self.processor_name)
            self.assertIs(processor.upstream, upstream)
            self.assertIs(processor.downstream, policy)

            upstream_head = upstream.recorder.head()
            downstream_head = policy.app.recorder.head()

            def fresh_metadata() -> dict[str, str]:
                correlation_id = uuid4()
                return {
                    "correlation_id": str(correlation_id),
                    "causation_id": str(correlation_id),
                }

            with set_metadata(fresh_metadata()):
                student = StudentEntity()
                position = upstream.save(student)

            processor.wait_for(position)
            self.assertEqual(1, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                student = StudentEntity()
                position = upstream.save(student)

            processor.wait_for(position)
            self.assertEqual(2, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                student = StudentEntity()
                position = upstream.save(student)

            processor.wait_for(position)
            self.assertEqual(3, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                student = StudentEntity()
                student.change_name()
            position = upstream.save(student)

            processor.wait_for(position)
            self.assertEqual(4, policy.get_count(StudentRegistered))
            self.assertEqual(1, policy.get_count(StudentNameChanged))

            # Check the correlation and causation IDs.
            original_events: dict[str, TaggedProtocol[Decision]] = {}
            for tagged_event in upstream.events.read(
                after=upstream_head,
                limit=10,
            ):
                self.assertNotIsInstance(
                    tagged_event.decision,
                    (CounterEntity.Created, CounterEntity.Incremented),
                )
                self.assertEqual(
                    tagged_event.metadata["correlation_id"],
                    tagged_event.metadata["causation_id"],
                )
                original_events[str(tagged_event.event_id)] = tagged_event

            for tagged_event in policy.app.events.read(
                after=downstream_head,
                limit=10,
            ):
                self.assertIsInstance(
                    tagged_event.decision,
                    (CounterEntity.Created, CounterEntity.Incremented),
                )
                if isinstance(
                    tagged_event.decision,
                    (CounterEntity.Created, CounterEntity.Incremented),
                ):
                    self.assertIn(
                        tagged_event.metadata["causation_id"], original_events
                    )
                    causal_event = original_events[
                        tagged_event.metadata["causation_id"]
                    ]
                    self.assertEqual(
                        causal_event.metadata["correlation_id"],
                        tagged_event.metadata["correlation_id"],
                    )

    def test_event_sourced_projection_consume_own_events(self) -> None:
        # Construct the consumer.
        with (
            EventCountingWithDcb.construct(
                env=self.env, context_name="upstream"
            ) as policy,
            policy.process_self(self.processor_name) as processor,
        ):

            self.assertEqual(processor.name, self.processor_name)
            self.assertIs(processor.upstream, policy.app)
            self.assertIs(processor.downstream, policy)

            app = policy.app
            head = app.recorder.head()

            def fresh_metadata() -> dict[str, str]:
                correlation_id = uuid4()
                return {
                    "correlation_id": str(correlation_id),
                    "causation_id": str(correlation_id),
                }

            with set_metadata(fresh_metadata()):
                position = app.save(StudentEntity())

            processor.wait_for(position)
            self.assertEqual(1, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                position = app.save(StudentEntity())

            processor.wait_for(position)
            self.assertEqual(2, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                position = app.save(StudentEntity())

            processor.wait_for(position)
            self.assertEqual(3, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with set_metadata(fresh_metadata()):
                aggregate = StudentEntity()
                aggregate.change_name()

            position = app.save(aggregate)

            processor.wait_for(position)
            self.assertEqual(4, policy.get_count(StudentRegistered))
            self.assertEqual(1, policy.get_count(StudentNameChanged))

            # Check the correlation and causation IDs.
            original_events: dict[str, TaggedProtocol[Decision]] = {}
            for tagged_event in app.events.read(after=head):
                if isinstance(
                    tagged_event.decision,
                    (CounterEntity.Created, CounterEntity.Incremented),
                ):
                    continue
                self.assertEqual(
                    tagged_event.metadata["correlation_id"],
                    tagged_event.metadata["causation_id"],
                )
                original_events[str(tagged_event.event_id)] = tagged_event

            for tagged_event in policy.app.events.read(after=head):
                if not isinstance(
                    tagged_event.decision,
                    (CounterEntity.Created, CounterEntity.Incremented),
                ):
                    continue
                self.assertIn(tagged_event.metadata["causation_id"], original_events)
                causal_event = original_events[tagged_event.metadata["causation_id"]]
                self.assertEqual(
                    causal_event.metadata["correlation_id"],
                    tagged_event.metadata["correlation_id"],
                )
