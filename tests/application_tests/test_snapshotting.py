from decimal import Decimal
from typing import Any
from unittest import TestCase

from eventsourcing import dataclasses, msgspec, pydantic
from eventsourcing.domain import Streamed
from eventsourcing.persistence.common import AbstractTranscoder
from eventsourcing.persistence.streams import StreamedDecisionMapper, StreamsEventStore
from eventsourcing.sqlite import SQLiteAggregateRecorder, SQLiteDatastore
from eventsourcing.tests.bank_account_aggregate_with_dataclasses import (
    BankAccountAggregateWithDataclasses,
)
from eventsourcing.tests.bank_account_aggregate_with_msgspec import (
    BankAccountAggregateWithMsgspec,
)
from eventsourcing.tests.bank_account_aggregate_with_pydantic import (
    BankAccountAggregateWithPydantic,
)


class TestSnapshotting(TestCase):
    def test_snapshotting_with_dataclasses(self) -> None:
        self._test_snapshotting(
            BankAccountAggregateWithDataclasses, dataclasses.Transcoder()
        )

    def test_snapshotting_with_msgspec(self) -> None:
        self._test_snapshotting(BankAccountAggregateWithMsgspec, msgspec.Transcoder())

    def test_snapshotting_with_pydantic(self) -> None:
        self._test_snapshotting(BankAccountAggregateWithPydantic, pydantic.Transcoder())

    def _test_snapshotting[
        TAggregate: (
            BankAccountAggregateWithDataclasses,
            BankAccountAggregateWithMsgspec,
            BankAccountAggregateWithPydantic,
        )
    ](
        self,
        aggregate_cls: type[TAggregate],
        transcoder: AbstractTranscoder[Any],
    ) -> None:
        # Open an account.
        account = aggregate_cls.open(
            full_name="Alice",
            email_address="alice@example.com",
        )

        # Credit the account.
        account.append_transaction(Decimal("10.00"))
        account.append_transaction(Decimal("25.00"))
        account.append_transaction(Decimal("30.00"))

        recorder = SQLiteAggregateRecorder(
            SQLiteDatastore(":memory:"),
            events_table_name="snapshots",
        )
        snapshot_store = StreamsEventStore[Any](
            mapper=StreamedDecisionMapper(transcoder=transcoder),
            recorder=recorder,
        )
        recorder.create_table()

        # Clear pending events.
        account.collect_triggered_events()

        # Take and store snapshot.
        #  - note: mypy does constrained TypeVar evaluation; pyrefly and pyright don't
        snapshot_store.put([
            aggregate_cls.Snapshot.take(
                account  # pyrefly: ignore[bad-argument-type]  # pyright: ignore[reportArgumentType]
            )
        ])

        # Get snapshot.
        snapshots = snapshot_store.get(account.id, desc=True, limit=1)
        snapshot = next(snapshots)
        assert isinstance(snapshot, Streamed)
        assert isinstance(snapshot.decision, aggregate_cls.Snapshot)

        # Reconstruct the bank account.
        copy = snapshot.mutate(aggregate_cls.__new__(aggregate_cls))
        assert isinstance(copy, aggregate_cls)

        # Check copy has correct attribute values.
        assert copy.id == account.id
        assert copy.balance == Decimal("65.00")
