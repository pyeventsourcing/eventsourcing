from __future__ import annotations

from typing import TYPE_CHECKING, override
from unittest import TestCase
from uuid import NAMESPACE_URL, uuid4, uuid5

from eventsourcing.dataclasses import AggregatesApplication, Decision, Transcoder
from eventsourcing.dataclasses.legacy import (
    DatetimeAsISO,
    DecimalAsStr,
    LegacyJSONTranscoder,
    UUIDAsHex,
)
from eventsourcing.decorator import triggers
from eventsourcing.domain import EventSourcedLog, GenericAggregate
from eventsourcing.persistence.streams import StreamedDecisionMapper, StreamsEventStore
from eventsourcing.popo import POPOAggregateRecorder

if TYPE_CHECKING:
    from eventsourcing.types import StreamedProtocol
    from eventsourcing.utils import EnvType


class TestEventSourcedLog(TestCase):
    def test_logging_aggregate_ids(self) -> None:
        class LoggedID(Decision):
            aggregate_id: str

        transcoder = LegacyJSONTranscoder()
        transcoder.register(UUIDAsHex())
        transcoder.register(DecimalAsStr())
        transcoder.register(DatetimeAsISO())

        event_recorder = POPOAggregateRecorder()
        event_store = StreamsEventStore[Decision](
            mapper=StreamedDecisionMapper(transcoder=transcoder),
            recorder=event_recorder,
        )

        log = EventSourcedLog(
            event_store=event_store,
            stream_id=str(uuid5(NAMESPACE_URL, "/aggregates")),
            event_cls=LoggedID,
        )
        id1 = str(uuid4())
        id2 = str(uuid4())
        id3 = str(uuid4())

        self.assertEqual(log.get_first(), None)
        self.assertEqual(log.get_last(), None)
        logged = log.trigger_decision(aggregate_id=id1)
        event_store.put([logged])
        first = log.get_first()
        assert first
        self.assertEqual(first.decision.aggregate_id, id1)
        last = log.get_last()
        assert last
        self.assertEqual(last.decision.aggregate_id, id1)
        logged = log.trigger_decision(aggregate_id=id2)
        event_store.put([logged])
        last = log.get_last()
        assert last
        self.assertEqual(last.decision.aggregate_id, id2)
        logged = log.trigger_decision(aggregate_id=id3, next_stream_position=3)
        event_store.put([logged])
        last = log.get_last()
        assert last
        self.assertEqual(last.decision.aggregate_id, id3)
        first = log.get_first()
        assert first
        self.assertEqual(first.decision.aggregate_id, id1)

        ids = [e.decision.aggregate_id for e in log.get()]
        self.assertEqual(ids, [id1, id2, id3])

        ids = [e.decision.aggregate_id for e in log.get(gt=1)]
        self.assertEqual(ids, [id2, id3])

        ids = [e.decision.aggregate_id for e in log.get(lte=2)]
        self.assertEqual(ids, [id1, id2])

        ids = [e.decision.aggregate_id for e in log.get(limit=1)]
        self.assertEqual(ids, [id1])

        ids = [e.decision.aggregate_id for e in log.get(desc=True)]
        self.assertEqual(ids, [id3, id2, id1])

    def test_with_application(self) -> None:
        class LoggedID(Decision):
            aggregate_id: str

        class MyAggregate(GenericAggregate[Decision]):
            class Created(Decision):
                pass

            @triggers(Created)
            def __init__(self) -> None:
                pass

        class MyApplication(AggregatesApplication):
            def __init__(
                self, *, env: EnvType | None = None, context_name: str | None = None
            ):
                super().__init__(env=env, context_name=context_name)
                self.aggregate_log = EventSourcedLog(
                    event_store=self.events,
                    stream_id=str(uuid5(NAMESPACE_URL, "/aggregates")),
                    event_cls=LoggedID,
                )

            def create_aggregate(self) -> str:
                aggregate = MyAggregate()
                logged_id = self.aggregate_log.trigger_decision(
                    aggregate_id=aggregate.id
                )
                self.save(aggregate, logged_id)
                return aggregate.id

            @override
            def construct_transcoder(
                self,
            ) -> Transcoder:
                transcoder = LegacyJSONTranscoder()
                transcoder.register(UUIDAsHex())
                transcoder.register(DecimalAsStr())
                transcoder.register(DatetimeAsISO())
                return transcoder

        app = MyApplication()

        self.assertEqual(app.aggregate_log.get_last(), None)

        aggregate1_id = app.create_aggregate()
        last = app.aggregate_log.get_last()
        assert last
        self.assertEqual(last.decision.aggregate_id, aggregate1_id)

        aggregate2_id = app.create_aggregate()
        last = app.aggregate_log.get_last()
        assert last
        self.assertEqual(last.decision.aggregate_id, aggregate2_id)

        aggregate_ids = [i.decision.aggregate_id for i in app.aggregate_log.get()]
        self.assertEqual(aggregate_ids, [aggregate1_id, aggregate2_id])

    def test_subclasses(self) -> None:
        transcoder = LegacyJSONTranscoder()
        transcoder.register(UUIDAsHex())
        transcoder.register(DecimalAsStr())
        transcoder.register(DatetimeAsISO())

        event_recorder = POPOAggregateRecorder()
        event_store = StreamsEventStore[Decision](
            mapper=StreamedDecisionMapper(transcoder=transcoder),
            recorder=event_recorder,
        )

        class TransactionLogEvent(Decision):
            pass

        class AccountCredited(TransactionLogEvent):
            pass

        class AccountDebited(TransactionLogEvent):
            pass

        # Subclass EventSourcedLog.
        class TransactionLog(EventSourcedLog[Decision, TransactionLogEvent]):
            def account_credited(self) -> StreamedProtocol[Decision]:
                return self._trigger_decision(logged_cls=AccountCredited)

            def account_debited(self) -> StreamedProtocol[Decision]:
                return self._trigger_decision(logged_cls=AccountDebited)

        transaction_log = TransactionLog(
            event_store=event_store,
            stream_id=str(uuid5(NAMESPACE_URL, "/aggregates")),
            event_cls=TransactionLogEvent,
        )

        account_credited = transaction_log.account_credited()
        self.assertIsInstance(account_credited.decision, AccountCredited)

        account_debited = transaction_log.account_debited()
        self.assertIsInstance(account_debited.decision, AccountDebited)
