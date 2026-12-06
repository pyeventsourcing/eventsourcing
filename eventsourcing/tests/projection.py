from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, assert_never, override
from unittest import TestCase
from uuid import NAMESPACE_URL, uuid4, uuid5

from eventsourcing.application import (
    AggregateNotFoundError,
    ProcessingEvent,
)
from eventsourcing.decorator import triggers
from eventsourcing.domain import GenericEnvelope, GenericPerspective
from eventsourcing.errors import IntegrityError
from eventsourcing.metadata import metadata, put_metadata_in_context
from eventsourcing.msgspec import (
    Aggregate,
    AggregatesApplication,
    AggregatesReadModelPolicy,
    DcbApplication,
    DcbReadModelPolicy,
    Decision,
    EnduringObject,
)
from eventsourcing.persistence.common import (
    AbstractTrackingRecorder,
    TrackingInfo,
)
from eventsourcing.persistence.dcb import NotFoundError
from eventsourcing.projection import (
    TrackingReadModelPolicy,
)
from eventsourcing.types import EnvelopeProtocol
from eventsourcing.utils import get_topic

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from eventsourcing.types import (
        StreamedProtocol,
        TaggedProtocol,
    )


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


class StudentAnalyticsReadModelTestCase(TestCase):
    def construct_read_model(self) -> StudentAnalyticsReadModel:
        raise NotImplementedError

    def test(self) -> None:
        # Construct read model object.
        r = self.construct_read_model()

        # Check the read model object is a tracking recorder.
        self.assertIsInstance(r, AbstractTrackingRecorder)

        # Check the read model has processed no events.
        self.assertIsNone(r.max_tracking_id("upstream"))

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
        self.assertEqual(r.max_tracking_id("upstream"), 3)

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
        r.wait("upstream", 3)

        # Check the wait() method raises a TimeoutError when
        # we wait for a postion that has not been recorded.
        with self.assertRaises(TimeoutError):
            r.wait("upstream", 4, timeout=0.5)


class SpannerThrownError(Exception):
    pass


class SpannerThrown(Decision):
    student_id: str
    # # Avoid segmentation violation with Python 3.13
    # # and MsgStruct instances with zero attributes.
    # thing_id: str
    # a: str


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
    def trigger_decision[**P](
        self,
        decision_cls: Callable[P, Decision],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        if "student_id" not in kwargs:
            kwargs["student_id"] = self.id
        super().trigger_decision(decision_cls, *args, **kwargs)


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
    TrackingReadModelPolicy[GenericEnvelope[Decision], StudentAnalyticsReadModel]
):
    read_model_name = "eventcounters"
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
                self.read_model.insert_tracking(tracking)


class AggregatesToReadModelTestCase[TReadModel: StudentAnalyticsReadModel](
    TestCase, ABC
):
    read_model_class: type[TReadModel]
    env: ClassVar[dict[str, str]] = {}

    def test_event_counters_projection(self) -> None:
        with (
            AggregatesApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream) as p,
        ):
            # Write some events.
            aggregate = StudentAggregate(student_id=str(uuid4()))
            aggregate.change_name()
            aggregate.change_name()
            notication_id = p.upstream.save(aggregate)

            # Wait for the events to be processed.
            p.wait(
                notification_id=notication_id,
                timeout=100,
            )

            # Query the read model.
            self.assertEqual(p.downstream.get_student_registered_counter(), 1)
            self.assertEqual(p.downstream.get_student_name_changed_counter(), 2)

            # Write some more events.
            aggregate = StudentAggregate(student_id=str(uuid4()))
            aggregate.change_name()
            aggregate.change_name()
            notification_id = p.upstream.save(aggregate)

            # Wait for the events to be processed.
            p.wait(
                notification_id=notification_id,
                timeout=100,
            )

            # Query the read model.
            self.assertEqual(p.downstream.get_student_registered_counter(), 2)
            self.assertEqual(p.downstream.get_student_name_changed_counter(), 4)

    def test_run_forever_raises_projection_error(self) -> None:
        with (
            AggregatesApplication(env=self.env) as upstream,
            StudentAnalyticsReadModelPolicy.construct(
                self.read_model_class,
                self.env,
            ) as policy,
            policy.process(upstream) as p,
        ):
            # Write some events.
            aggregate = StudentAggregate(student_id=str(uuid4()))
            aggregate.trigger_decision(SpannerThrown, student_id=aggregate.id)
            notification_id = p.upstream.save(aggregate)

            # Projection runner terminates with projection error.
            with self.assertRaises(SpannerThrownError):
                p.run_forever(timeout=5)

            # Wait times out (event has not been processed).
            with self.assertRaises(TimeoutError):
                p.downstream.wait(
                    context_name=p.upstream.environment.name,
                    notification_id=notification_id,
                )

            # Wait times out (event has not been processed).
            with self.assertRaises(SpannerThrownError):
                p.wait(notification_id)


class DcbToReadModelTestCase(TestCase, ABC):
    read_model_class: type[StudentAnalyticsReadModel]

    @override
    def setUp(self) -> None:
        super().setUp()
        self.env = self.build_env()

    def build_env(self) -> dict[str, str]:
        return {}

    def test_event_counters_projection(self) -> None:
        with StudentAnalyticsReadModelPolicy.construct(
            read_model_class=self.read_model_class,
            env=self.env,
        ).process(DcbApplication(env=self.env)) as p:

            # Write some events.
            student = StudentEntity()
            student.change_name()
            student.change_name()
            self.assertEqual(3, len(student.new_envelopes))
            position = p.upstream.repository.save(student)

            # Wait for the events to be processed.
            p.wait(position)

            # Query the read model.
            self.assertEqual(p.downstream.get_student_registered_counter(), 1)
            self.assertEqual(p.downstream.get_student_name_changed_counter(), 2)

            # Write some more events.
            student = StudentEntity()
            student.change_name()
            student.change_name()
            position = p.upstream.repository.save(student)

            # Wait for the events to be processed.
            p.wait(position)

            # Query the read model.
            self.assertEqual(p.downstream.get_student_registered_counter(), 2)
            self.assertEqual(p.downstream.get_student_name_changed_counter(), 4)

    def test_run_forever_raises_projection_error(self) -> None:
        with StudentAnalyticsReadModelPolicy.construct(
            read_model_class=self.read_model_class,
            env=self.env,
        ).process(DcbApplication(env=self.env)) as p:
            # Write some events.
            student = StudentEntity()
            student.change_name()
            student.trigger_decision(SpannerThrown, student_id=student.id)
            position = p.upstream.repository.save(student)

            # Runner terminates with projection error.
            # p.run_forever(timeout=5)
            with self.assertRaises(SpannerThrownError):
                p.run_forever(timeout=5)

            # Wait times out (event has not been processed).
            with self.assertRaises(TimeoutError):
                p.downstream.wait(
                    context_name=p.upstream.environment.name,
                    notification_id=position,
                )
            with self.assertRaises(SpannerThrownError):
                p.wait(position)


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


class EventCountingAggregatesReadModel(
    AggregatesReadModelPolicy[EnvelopeProtocol[Any]]
):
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
            except AggregateNotFoundError:
                counter = CounterAggregate(name=topic)
            counter.increment()
            processing_event.collect_new_envelopes(counter)

    def get_count(self, domain_event_class: type[Any]) -> int:
        topic = get_topic(domain_event_class)
        counter_id = CounterAggregate.create_id(topic)
        try:
            counter = self.app.repository.get(counter_id, CounterAggregate)
        except AggregateNotFoundError:
            return 0
        return counter.count


class AggregatesToAggregatesTestCase(TestCase):
    env: ClassVar[dict[str, str]] = {}

    def test_event_sourced_projection(self) -> None:
        with EventCountingAggregatesReadModel.construct(env=self.env).process(
            AggregatesApplication(env=self.env)
        ) as p:
            app_max_id = p.upstream.recorder.max_notification_id()
            projection_max_id = p.downstream.app.recorder.max_notification_id()

            def fresh_metadata() -> dict[str, str]:
                correlation_id = uuid4()
                return {
                    "correlation_id": str(correlation_id),
                    "causation_id": str(correlation_id),
                }

            with metadata(fresh_metadata()):
                notification_id = p.upstream.save(
                    StudentAggregate(student_id=str(uuid4()))
                )
            p.wait(notification_id)
            self.assertEqual(1, p.downstream.get_count(StudentRegistered))
            self.assertEqual(0, p.downstream.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                notification_id = p.upstream.save(
                    StudentAggregate(student_id=str(uuid4()))
                )
            p.wait(notification_id)
            self.assertEqual(2, p.downstream.get_count(StudentRegistered))
            self.assertEqual(0, p.downstream.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                notification_id = p.upstream.save(
                    StudentAggregate(student_id=str(uuid4()))
                )
            p.wait(notification_id)
            self.assertEqual(3, p.downstream.get_count(StudentRegistered))
            self.assertEqual(0, p.downstream.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                aggregate = StudentAggregate(student_id=str(uuid4()))
                aggregate.change_name()
            notification_id = p.upstream.save(aggregate)
            p.wait(notification_id)
            self.assertEqual(4, p.downstream.get_count(StudentRegistered))
            self.assertEqual(1, p.downstream.get_count(StudentNameChanged))

            # Check the correlation and causation IDs.
            original_events: dict[str, StreamedProtocol[Decision]] = {}
            for notification in p.upstream.notification_log.select(
                start=app_max_id,
                limit=10,
                inclusive_of_start=False,
            ):
                domain_event = p.downstream.app.mapper.to_domain_event(notification)
                self.assertEqual(
                    domain_event.metadata["correlation_id"],
                    domain_event.metadata["causation_id"],
                )
                original_events[str(domain_event.event_id)] = domain_event

            for notification in p.downstream.app.notification_log.select(
                start=projection_max_id,
                limit=10,
                inclusive_of_start=False,
            ):
                domain_event = p.downstream.app.mapper.to_domain_event(notification)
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


class EventCountingDcbReadModel(DcbReadModelPolicy[EnvelopeProtocol[UpstreamTypes]]):
    read_model_name: ClassVar[str] = "counters"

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


class DcbToDcbReadModelTestCase(TestCase):
    @override
    def setUp(self) -> None:
        super().setUp()
        self.env = self.build_env()

    def build_env(self) -> dict[str, str]:
        return {}

    def test_event_sourced_projection_separate_upstream_and_downstream(self) -> None:
        # Construct the consumer.
        with (
            # Upstream DCB event-sourced application.
            DcbApplication(
                env=self.env,
                context_name="upstream",
            ) as upstream,
            # Downstream DCB event-sourced read model.
            EventCountingDcbReadModel.construct(
                env=self.env,
                context_name="counters",
            ) as downstream,
            # Event processor subscribes to upstream and feeds downstream.
            downstream.process(upstream) as processor,
        ):
            upstream_head = upstream.recorder.head()
            downstream_head = downstream.read_model.recorder.head()

            def fresh_metadata() -> dict[str, str]:
                correlation_id = uuid4()
                return {
                    "correlation_id": str(correlation_id),
                    "causation_id": str(correlation_id),
                }

            with put_metadata_in_context(fresh_metadata()):
                position = upstream.repository.save(StudentEntity())
            processor.wait(position)

            self.assertEqual(1, downstream.get_count(StudentRegistered))
            self.assertEqual(0, downstream.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                position = upstream.repository.save(StudentEntity())
            processor.wait(position)

            self.assertEqual(2, downstream.get_count(StudentRegistered))
            self.assertEqual(0, downstream.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                position = upstream.repository.save(StudentEntity())
            processor.wait(position)

            self.assertEqual(3, downstream.get_count(StudentRegistered))
            self.assertEqual(0, downstream.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                aggregate = StudentEntity()
                aggregate.change_name()
            position = upstream.repository.save(aggregate)
            processor.wait(position)

            self.assertEqual(4, downstream.get_count(StudentRegistered))
            self.assertEqual(1, downstream.get_count(StudentNameChanged))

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

            for tagged_event in downstream.read_model.events.read(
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
        with EventCountingDcbReadModel.construct(env=self.env).process_self() as p:
            app = p.upstream
            policy = p.downstream
            head = app.recorder.head()

            def fresh_metadata() -> dict[str, str]:
                correlation_id = uuid4()
                return {
                    "correlation_id": str(correlation_id),
                    "causation_id": str(correlation_id),
                }

            with put_metadata_in_context(fresh_metadata()):
                position = app.repository.save(StudentEntity())
            p.wait(position)

            self.assertEqual(1, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                position = app.repository.save(StudentEntity())
            p.wait(position)

            self.assertEqual(2, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                position = app.repository.save(StudentEntity())
            p.wait(position)

            self.assertEqual(3, policy.get_count(StudentRegistered))
            self.assertEqual(0, policy.get_count(StudentNameChanged))

            with put_metadata_in_context(fresh_metadata()):
                aggregate = StudentEntity()
                aggregate.change_name()
            position = app.repository.save(aggregate)
            p.wait(position)

            self.assertEqual(4, policy.get_count(StudentRegistered))
            self.assertEqual(1, policy.get_count(StudentNameChanged))

            # Check the correlation and causation IDs.
            original_events: dict[str, TaggedProtocol[Decision]] = {}
            for tagged_event in app.events.read(after=head):
                if not isinstance(
                    tagged_event.decision,
                    (CounterEntity.Created, CounterEntity.Incremented),
                ):
                    self.assertEqual(
                        tagged_event.metadata["correlation_id"],
                        tagged_event.metadata["causation_id"],
                    )
                    original_events[str(tagged_event.event_id)] = tagged_event

            for tagged_event in policy.read_model.events.read(after=head):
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
