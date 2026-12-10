from __future__ import annotations

import threading
import warnings
import weakref
from threading import Event
from time import sleep
from typing import TYPE_CHECKING, Any, ClassVar, override
from unittest import TestCase
from uuid import uuid4

from eventsourcing.errors import EventProcessorStoppedError
from eventsourcing.msgspec import AggregatesApplication, Transcoder
from eventsourcing.persistence.common import AbstractTrackingRecorder
from eventsourcing.persistence.streams import StreamedDecisionMapper
from eventsourcing.projection import (
    EventProcessor,
    TrackingRecorderPolicy,
)
from eventsourcing.tests.projection import (
    SpannerThrown,
    SpannerThrownError,
    StudentAggregate,
    StudentAnalyticsReadModel,
    StudentAnalyticsReadModelPolicy,
    StudentNameChanged,
)
from eventsourcing.utils import get_topic
from tests.projection_tests.test_projection_with_popo import (
    StudentAnalyticsReadModelWithPOPO,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from eventsourcing.persistence.common import TrackingInfo


class TestEventProcessor(TestCase):
    env: ClassVar[dict[str, str]] = {
        "MAPPER_TOPIC": get_topic(StreamedDecisionMapper),
        "TRANSCODER_TOPIC": get_topic(Transcoder),
        "PERSISTENCE_MODULE": "eventsourcing.popo",
    }

    def test_run_read_model(self) -> None:
        with (
            StudentAnalyticsReadModelPolicy.construct(
                read_model_class=StudentAnalyticsReadModelWithPOPO,
                env=self.env,
            ).process(AggregatesApplication(env=self.env)) as p,
        ):

            self.assertFalse(p.has_been_stopped)

            aggregate = StudentAggregate(student_id=str(uuid4()))
            aggregate.change_name()
            aggregate.change_name()
            notification_id = p.upstream.save(aggregate)

            p.wait(notification_id)
            self.assertEqual(p.downstream.get_student_registered_counter(), 1)
            self.assertEqual(p.downstream.get_student_name_changed_counter(), 2)

            aggregate = StudentAggregate(student_id=str(uuid4()))
            aggregate.change_name()
            aggregate.change_name()
            notification_id = p.upstream.save(aggregate)

            p.wait(notification_id)
            self.assertEqual(p.downstream.get_student_registered_counter(), 2)
            self.assertEqual(p.downstream.get_student_name_changed_counter(), 4)

            with self.assertRaises(TimeoutError):
                p.wait(
                    notification_id=(p.upstream.recorder.max_notification_id() or 0)
                    + 1,
                    timeout=0.1,
                )

            aggregate.trigger_event(SpannerThrown, student_id=aggregate.id)
            p.upstream.save(aggregate)

            with self.assertRaises(SpannerThrownError):
                p.run_forever()

        p = StudentAnalyticsReadModelPolicy.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(AggregatesApplication(env=self.env))

        aggregate = StudentAggregate(student_id=str(uuid4()))
        aggregate.trigger_event(SpannerThrown, student_id=aggregate.id)
        p.upstream.save(aggregate)

        with self.assertRaises(SpannerThrownError):
            p.wait(p.upstream.recorder.max_notification_id())

        self.assertTrue(p.has_been_stopped)

    def test_run_read_model_with_topics(self) -> None:
        class StudentAnalyticsReadModelPolicyWithTopics(
            StudentAnalyticsReadModelPolicy
        ):
            topics: ClassVar[Sequence[str]] = (get_topic(StudentNameChanged),)

        p = StudentAnalyticsReadModelPolicyWithTopics.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(AggregatesApplication(env=self.env))

        aggregate = StudentAggregate(student_id=str(uuid4()))
        aggregate.change_name()
        aggregate.change_name()
        notification_id = p.upstream.save(aggregate)

        p.wait(notification_id)
        # Should be zero because we didn't include Aggregate.Created topic.
        self.assertEqual(p.downstream.get_student_registered_counter(), 0)
        # Should be two because we did include Student.NameChanged topic.
        self.assertEqual(p.downstream.get_student_name_changed_counter(), 2)

    def test_runner_stop(self) -> None:
        # Call stop() before run_forever().
        with (
            StudentAnalyticsReadModelPolicy.construct(
                read_model_class=StudentAnalyticsReadModelWithPOPO,
                env=self.env,
            ).process(AggregatesApplication(env=self.env)) as p,
            self.assertRaises(TimeoutError),
        ):
            p.run_forever(timeout=1)

        # Call stop() before run_forever().
        with (
            StudentAnalyticsReadModelPolicy.construct(
                read_model_class=StudentAnalyticsReadModelWithPOPO,
                env=self.env,
            ).process(AggregatesApplication(env=self.env)) as p,
            self.assertRaises(EventProcessorStoppedError),
        ):
            p.stop()
            p.run_forever()

        # Call stop() before wait().
        with (
            StudentAnalyticsReadModelPolicy.construct(
                read_model_class=StudentAnalyticsReadModelWithPOPO,
                env=self.env,
            ).process(AggregatesApplication(env=self.env)) as p,
            self.assertRaises(EventProcessorStoppedError),
        ):
            p.stop()
            p.wait(10000)

        exception_raised = Event()
        thread_started = Event()
        errors: list[Exception] = []

        def call_runforever(
            p: EventProcessor[
                AggregatesApplication,
                StudentAnalyticsReadModel,
            ],
        ) -> None:
            errors.clear()
            exception_raised.clear()
            thread_started.set()
            try:
                p.run_forever()
            except Exception as e:
                errors.append(e)
                exception_raised.set()
            finally:
                thread_started.clear()

        def call_wait(
            p: EventProcessor[
                AggregatesApplication,
                StudentAnalyticsReadModel,
            ],
        ) -> None:
            errors.clear()
            exception_raised.clear()
            thread_started.set()
            try:
                p.wait(1)
            except Exception as e:
                errors.append(e)
                exception_raised.set()
            finally:
                thread_started.set()

        # Call stop() after run_forever().
        with (
            StudentAnalyticsReadModelPolicy.construct(
                read_model_class=StudentAnalyticsReadModelWithPOPO,
                env=self.env,
            ).process(AggregatesApplication(env=self.env)) as p,
            self.assertRaises(EventProcessorStoppedError),
        ):
            thread = threading.Thread(target=call_runforever, args=(p,))
            thread.start()
            thread_started.wait()
            sleep(0.1)
            p.stop()
            thread.join()
            if errors:
                raise errors[0]

        # Call stop() after wait().
        with (
            StudentAnalyticsReadModelPolicy.construct(
                read_model_class=StudentAnalyticsReadModelWithPOPO,
                env=self.env,
            ).process(AggregatesApplication(env=self.env)) as p,
            self.assertRaises(EventProcessorStoppedError),
        ):
            thread = threading.Thread(target=call_wait, args=(p,))
            thread.start()
            thread_started.wait()
            sleep(0.1)
            p.stop()
            thread.join()
            if errors:
                raise errors[0]

    def test_context_manager_is_an_event_processor(self) -> None:
        with StudentAnalyticsReadModelPolicy.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(AggregatesApplication(env=self.env)) as p:
            self.assertIsInstance(p, EventProcessor)

    def test_exit_stops_event_processor(self) -> None:
        p = StudentAnalyticsReadModelPolicy.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(AggregatesApplication(env=self.env))
        self.assertFalse(p.has_been_stopped)
        with p:
            self.assertFalse(p.has_been_stopped)
        self.assertTrue(p.has_been_stopped)

    def test_exit_doesnt_suppress_error(self) -> None:
        class TestError(Exception):
            pass

        with (
            self.assertRaises(TestError),
            StudentAnalyticsReadModelPolicy.construct(
                read_model_class=StudentAnalyticsReadModelWithPOPO,
                env=self.env,
            ).process(AggregatesApplication(env=self.env)),
        ):
            raise TestError

    def test_exit_raises_processing_error(self) -> None:
        with (
            self.assertRaises(BrokenPolicyError),
            BrokenReadModelPolicy.construct(
                read_model_class=StudentAnalyticsReadModelWithPOPO,
                env=self.env,
            ).process(AggregatesApplication(env=self.env)) as p,
        ):
            # Write an event.
            p.upstream.save(StudentAggregate(student_id=str(uuid4())))
            p.wait(1000, timeout=10)

    def test_warning_error_not_assigned_to_deleted_runner(self) -> None:

        # Construct an event processor.
        processor_name = "processor-1"
        p = BrokenReadModelPolicy.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(
            upstream=AggregatesApplication(env=self.env),
            processor_name=processor_name,
        )

        # Write an event.
        p.upstream.save(StudentAggregate(student_id=str(uuid4())))

        # Error should be assigned to the runner.
        with self.assertRaises(BrokenPolicyError):
            p.run_forever()

        # Write another event.
        p.upstream.save(StudentAggregate(student_id=str(uuid4())))

        # Get another application subscription
        subscription = p.upstream.application_subscription()

        # Get a reference to the policy.
        policy = p._policy

        # Construct another threading.Event.
        has_error = Event()

        # Get another weakref to the runner.
        ref = weakref.ref(p)

        # Delete the runner object.
        del p

        # Check the weakref returns None.
        self.assertIsNone(ref())

        # Call _event_processing_loop and catch warning.
        with warnings.catch_warnings(record=True) as w:
            EventProcessor[
                AggregatesApplication, AbstractTrackingRecorder
            ]._event_processing_loop(
                processor_name,
                subscription,
                policy,
                has_error,
                ref,
            )

            self.assertEqual(1, len(w))
            self.assertIs(w[-1].category, RuntimeWarning)
            last_message = w[-1].message
            self.assertIsInstance(last_message, RuntimeWarning)
            self.assertIn(
                "Event processor was deleted before error could be assigned:",
                str(last_message),
            )

        # Check the event was set anyway.
        self.assertTrue(has_error.is_set())

    def test_wait_raises_wait_interrupted_error(self) -> None:
        p = VerySlowReadModelPolicy.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(AggregatesApplication(env=self.env))
        p.upstream.save(StudentAggregate(student_id=str(uuid4())))
        with self.assertRaises(EventProcessorStoppedError):
            sleep(0.5)
            p.stop()
            p.wait(1000, timeout=10)

        with VerySlowReadModelPolicy.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(AggregatesApplication(env=self.env)) as p:
            p.upstream.save(StudentAggregate(student_id=str(uuid4())))
            sleep(0.5)
            p.stop()
            with self.assertRaises(EventProcessorStoppedError):
                p.wait(1000, timeout=10)

    def test_wait_raises_timeout_error(self) -> None:
        p = VerySlowReadModelPolicy.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(AggregatesApplication(env=self.env))
        p.upstream.save(StudentAggregate(student_id=str(uuid4())))
        with self.assertRaises(TimeoutError):
            sleep(0.5)
            p.wait(1000, timeout=0.1)

        p = VerySlowReadModelPolicy.construct(
            read_model_class=StudentAnalyticsReadModelWithPOPO,
            env=self.env,
        ).process(AggregatesApplication(env=self.env))
        p.upstream.save(StudentAggregate(student_id=str(uuid4())))
        with self.assertRaises(TimeoutError), p:
            sleep(0.5)
            p.wait(1000, timeout=0.1)


class BrokenPolicyError(Exception):
    pass


# Define a policy that raises an exception.
class BrokenReadModelPolicy(TrackingRecorderPolicy[Any, AbstractTrackingRecorder]):
    @override
    def process_event(self, envelope: Any, tracking: TrackingInfo) -> None:
        raise BrokenPolicyError


# Define a policy that stalls.
class VerySlowReadModelPolicy(TrackingRecorderPolicy[Any, AbstractTrackingRecorder]):
    @override
    def process_event(self, envelope: Any, tracking: TrackingInfo) -> None:
        sleep(2)
