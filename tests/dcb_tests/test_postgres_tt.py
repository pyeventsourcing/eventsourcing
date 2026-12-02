from __future__ import annotations

from time import sleep
from typing import override
from unittest import TestCase
from uuid import uuid4

from eventsourcing.dcb.api import DcbAppendCondition, DcbEvent, DcbQuery, DcbQueryItem
from eventsourcing.dcb.persistence import DcbInfrastructureFactory
from eventsourcing.dcb.postgres_tt import (
    PostgresDcbRecorderTT,
    PostgresDcbSubscription,
)
from eventsourcing.errors import ProgrammingError
from eventsourcing.persistence import IntegrityError
from eventsourcing.postgres import PostgresDatastore
from eventsourcing.tests.dcb import DcbRecorderTestCase
from eventsourcing.tests.postgres_utils import drop_tables
from eventsourcing.utils import Environment
from tests.dcb_tests.test_dcb import DcbConcurrentAppendTestCase, WithPostgres


class TestPostgresDcbRecorderTT(
    DcbRecorderTestCase[PostgresDcbRecorderTT], WithPostgres[PostgresDcbRecorderTT]
):
    postgres_dcb_recorder_class = PostgresDcbRecorderTT
    pool_size = 2  # +1 for the subscription listen thread

    @override
    def test_append_read(self) -> None:
        super().test_append_read()

    @override
    def test_append_subscribe(self) -> None:
        super().test_append_subscribe()

        # Also check subscription loop when select_limit is reached in pull loop.
        event = DcbEvent(
            type="type1", data=b"data1", tags=["tagX"], event_id=uuid4(), metadata={}
        )
        initial_position = self.recorder.append([event])
        with self.recorder.subscribe(after=initial_position) as subscription:
            assert isinstance(subscription, PostgresDcbSubscription)
            subscription.select_limit = 3
            self.recorder.append(events=([event] * 10))
            for _ in range(10):
                next(subscription)

        # Also check subscription loop when selecting zero in pull loop.
        subscribe = self.recorder.subscribe(after=initial_position)
        with subscribe:
            sleep(1)

        # Also check calling __next__ after stop().
        with self.assertRaises(StopIteration):
            subscription.__next__()

        # Also check calling __next__ after stop() after an error.
        subscription.stop()
        error = ValueError()
        subscription._thread_error = error
        with self.assertRaises(ValueError) as cm:
            subscription.__next__()
        self.assertEqual(error, cm.exception)

    def test_set_non_zero_lock_timeout(self) -> None:
        # Cover case of lock time being non-zero.
        # - involves executing some extra code
        with PostgresDatastore(
            dbname="eventsourcing",
            host="127.0.0.1",
            port="5432",
            user="eventsourcing",
            password="eventsourcing",  # noqa: S106
            lock_timeout=1,
        ) as datastore:
            recorder = PostgresDcbRecorderTT(datastore)
            recorder.create_table()
            recorder.append(
                [
                    DcbEvent(
                        type="t1",
                        data=b"",
                        tags=["t2", "t3"],
                        event_id=uuid4(),
                        metadata={},
                    )
                ],
                DcbAppendCondition(after=1),
            )


class TestPostgresTTDcbFactory(TestCase):
    @override
    def tearDown(self) -> None:
        drop_tables()

    def test_factory(self) -> None:
        env = Environment(
            env={
                "PERSISTENCE_MODULE": "eventsourcing.dcb.postgres_tt",
                "POSTGRES_DBNAME": "eventsourcing",
                "POSTGRES_HOST": "127.0.0.1",
                "POSTGRES_USER": "eventsourcing",
                "POSTGRES_PASSWORD": "eventsourcing",
            }
        )
        factory = DcbInfrastructureFactory.construct(environment=env)

        # create table is false
        factory.env["CREATE_TABLE"] = "f"
        recorder = factory.dcb_recorder()
        self.assertIsInstance(recorder, PostgresDcbRecorderTT)
        with self.assertRaises(ProgrammingError):
            recorder.read()


class TestPostgresDcbRecorderTTCommitOrderVsInsertOrder(
    DcbConcurrentAppendTestCase, WithPostgres[PostgresDcbRecorderTT]
):
    postgres_dcb_recorder_class = PostgresDcbRecorderTT

    def test_commit_vs_insert_order(self) -> None:
        self._test_commit_vs_insert_order(self.recorder)

    def test_fail_condition_is_effective(self) -> None:
        self._test_fail_condition_is_effective(self.recorder)

    def test_two_recorders_in_same_datastore_are_isolated(self) -> None:
        recorder_a = PostgresDcbRecorderTT(
            datastore=self.datastore, events_table_name="app_a_events"
        )
        recorder_b = PostgresDcbRecorderTT(
            datastore=self.datastore, events_table_name="app_b_events"
        )
        recorder_a.create_table()
        recorder_b.create_table()

        e_a = DcbEvent(type="TypeA", data=b"a", tags=["shared_tag"], event_id=uuid4())
        e_b = DcbEvent(type="TypeB", data=b"b", tags=["shared_tag"], event_id=uuid4())

        # Unconditional append to A must not appear in B
        self.assertEqual(1, recorder_a.append([e_a]))
        self.assertIsNone(recorder_b.head())
        self.assertEqual(0, len(list(recorder_b.read())))

        # Conditional append on shared_tag in B must succeed and write to B
        cond = DcbAppendCondition(
            fail_if_events_match=DcbQuery(items=[DcbQueryItem(tags=["shared_tag"])])
        )
        self.assertEqual(1, recorder_b.append([e_b], condition=cond))

        # Conditional append on shared_tag in A must still fail against A's event
        with self.assertRaises(IntegrityError):
            recorder_a.append([e_a], condition=cond)

        self.assertEqual([b"a"], [e.event.data for e in recorder_a.read()])
        self.assertEqual([b"b"], [e.event.data for e in recorder_b.read()])


del DcbRecorderTestCase
