from unittest import TestCase

from eventsourcing.application import AggregatesApplicationSubscription
from eventsourcing.dataclasses import Aggregate, AggregatesApplication, Decision
from eventsourcing.decorator import triggers
from eventsourcing.persistence.common import TrackingInfo
from eventsourcing.utils import get_topic


class SubscriptionFixture(Aggregate):
    class Created(Decision):
        pass

    class Next(Decision):
        pass

    @triggers(Created)
    def __init__(self) -> None:
        pass

    @triggers(Next)
    def do(self) -> None:
        pass


class TestApplicationSubscription(TestCase):
    def test(self) -> None:
        app = AggregatesApplication()

        head = app.recorder.head()

        aggregate = SubscriptionFixture()
        aggregate.do()
        aggregate.do()
        aggregate.do()
        app.save(aggregate)

        subscription = AggregatesApplicationSubscription[Decision](
            subscription=app.recorder.subscribe(
                after=head,
            ),
            mapper=app.mapper,
            context_name=app.environment.name,
        )

        # Catch up.
        event, tracking = next(subscription)
        self.assertIsInstance(event.decision, SubscriptionFixture.Created)
        self.assertIsInstance(tracking, TrackingInfo)
        self.assertEqual(tracking.context_name, app.environment.name)
        if head is not None:
            self.assertGreater(tracking.position, head)

        for event, tracking in subscription:
            self.assertIsInstance(event.decision, SubscriptionFixture.Next)
            self.assertIsInstance(tracking, TrackingInfo)
            self.assertEqual(tracking.context_name, app.environment.name)
            if head is not None:
                self.assertGreater(tracking.position, head)
            if tracking.position == app.recorder.head():
                break

        head = app.recorder.head()

        aggregate.do()
        aggregate.do()
        aggregate.do()
        app.save(aggregate)

        # Continue.
        for event, tracking in subscription:
            self.assertIsInstance(event.decision, SubscriptionFixture.Next)
            self.assertIsInstance(tracking, TrackingInfo)
            self.assertEqual(tracking.context_name, app.environment.name)
            if head is not None:
                self.assertGreater(tracking.position, head)
            if tracking.position == app.recorder.head():
                break

        # Check 'topics' are effective.
        class FilteredEvent(Decision):
            pass

        aggregate.trigger_event(FilteredEvent)
        app.save(aggregate)

        subscription = AggregatesApplicationSubscription(
            subscription=app.recorder.subscribe(
                after=head,
                topics=[get_topic(FilteredEvent)],
            ),
            mapper=app.mapper,
            context_name=app.environment.name,
        )

        for event, _ in subscription:
            if not isinstance(event.decision, FilteredEvent):
                self.fail(f"Got an unexpected domain event: {event.decision}")
            break
