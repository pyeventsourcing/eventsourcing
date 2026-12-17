from __future__ import annotations

import traceback
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Event, get_ident
from time import sleep
from typing import TYPE_CHECKING, Any, ClassVar, override
from unittest import TestCase
from uuid import uuid4

from eventsourcing import dataclasses, msgspec, pydantic
from eventsourcing.application import (
    GenericAggregatesApplication,
)
from eventsourcing.decorator import triggers
from eventsourcing.domain import GenericAggregate
from eventsourcing.errors import (
    InfrastructureFactoryError,
    IntegrityError,
    NotFoundError,
)
from eventsourcing.persistence.streams import (
    StreamedDecisionMapper,
    StreamsInfrastructureFactory,
)
from eventsourcing.tests.bank_account_aggregate_with_dataclasses import (
    BankAccountAggregateWithDataclasses,
)
from eventsourcing.tests.bank_account_aggregate_with_msgspec import (
    BankAccountAggregateWithMsgspec,
)
from eventsourcing.tests.bank_account_aggregate_with_pydantic import (
    BankAccountAggregateWithPydantic,
)
from eventsourcing.utils import EnvType, get_topic

if TYPE_CHECKING:
    from datetime import datetime


class TestAggregatesApplication(TestCase):

    class MyAggregate(pydantic.Aggregate):
        class Created(pydantic.Decision):
            pass

        class Next(pydantic.Decision):
            pass

        @triggers(Created)
        def __init__(self) -> None:
            pass

        @triggers(Next)
        def do(self) -> None:
            pass

    @override
    def setUp(self) -> None:
        self.env: dict[str, str] = {
            "MAPPER_TOPIC": get_topic(StreamedDecisionMapper),
            "TRANSCODER_TOPIC": get_topic(pydantic.Transcoder),
        }

    def test_context_name(self) -> None:
        self.assertEqual(
            GenericAggregatesApplication.default_context_name,
            "Application",
        )

        class MyAggregatesApplication1(dataclasses.AggregatesApplication):
            pass

        self.assertEqual(
            MyAggregatesApplication1.default_context_name, "MyAggregatesApplication1"
        )

        my_context_name = "MyBoundedContext"

        class MyAggregatesApplication2(
            GenericAggregatesApplication[dataclasses.Decision]
        ):
            default_context_name = my_context_name

        self.assertEqual(MyAggregatesApplication2.default_context_name, my_context_name)

        self.assertEqual(
            pydantic.AggregatesApplication(
                context_name=my_context_name
            ).environment.name,
            my_context_name,
        )

    def test_as_context_manager(self) -> None:
        with pydantic.AggregatesApplication(env=self.env):
            pass

    def test_resolve_persistence_topics(self) -> None:
        # None specified.
        app = pydantic.AggregatesApplication(env=self.env)
        self.assertIsInstance(app.factory, StreamsInfrastructureFactory)

        # Check 'PERSISTENCE_MODULE' resolves to a class.
        env = {"PERSISTENCE_MODULE": "eventsourcing.popo"}
        env.update(self.env)
        app = pydantic.AggregatesApplication(env=env)
        self.assertIsInstance(app.factory, StreamsInfrastructureFactory)

        # Check exceptions.
        with self.assertRaises(InfrastructureFactoryError) as cm:
            pydantic.AggregatesApplication(
                env={"PERSISTENCE_MODULE": "eventsourcing.application"}
            )
        self.assertIn(
            "Found 0 StreamsInfrastructureFactory classes in "
            "'eventsourcing.application', expected 1:",
            cm.exception.args[0],
        )

        with self.assertRaises(InfrastructureFactoryError) as cm:
            pydantic.AggregatesApplication(
                env={"PERSISTENCE_MODULE": "eventsourcing.application:Application"}
            )
        self.assertIn(
            "Failed to resolve persistence module topic: "
            "'eventsourcing.application:Application'",
            cm.exception.args[0],
        )

    def test_save_returns_notification_id(self) -> None:
        app = pydantic.AggregatesApplication(env=self.env)

        notification_id = app.save()
        self.assertIsNone(notification_id)

        notification_id = app.save(None)
        self.assertIsNone(notification_id)

        notification_id = app.save(self.MyAggregate())
        self.assertEqual(notification_id, 1)

        notification_id = app.save(self.MyAggregate())
        self.assertEqual(notification_id, 2)

        notification_id = app.save(self.MyAggregate(), self.MyAggregate())
        self.assertEqual(notification_id, 4)

    def test_take_snapshot_raises_assertion_error_if_snapshotting_not_enabled(
        self,
    ) -> None:
        app = pydantic.AggregatesApplication(env=self.env)
        with self.assertRaises(AssertionError) as cm:
            app.take_snapshot(str(uuid4()))
        self.assertEqual(
            cm.exception.args[0],
            "Can't take snapshot without snapshots store. Please "
            "set environment variable IS_SNAPSHOTTING_ENABLED to "
            "a true value (e.g. 'y'), or set 'is_snapshotting_enabled' "
            "on application class, or set 'snapshotting_intervals' on "
            "application class.",
        )

    def test_application_with_cached_aggregates_and_fastforward(self) -> None:
        self.env["AGGREGATE_CACHE_MAXSIZE"] = "10"
        app = pydantic.AggregatesApplication(env=self.env)

        aggregate = self.MyAggregate()
        app.save(aggregate)
        # Should not put the aggregate in the cache.
        assert app.repository.cache is not None  # for mypy
        with self.assertRaises(KeyError):
            self.assertEqual(aggregate, app.repository.cache.get(aggregate.id))

        # Getting the aggregate should put aggregate in the cache.
        app.repository.get(aggregate.id, self.MyAggregate)
        self.assertEqual(aggregate, app.repository.cache.get(aggregate.id))

        # Triggering a subsequent event shouldn't update the cache.
        aggregate.trigger_event(self.MyAggregate.Next)
        app.save(aggregate)
        self.assertNotEqual(aggregate, app.repository.cache.get(aggregate.id))
        self.assertEqual(
            aggregate.version, app.repository.cache.get(aggregate.id).version + 1
        )

        # Getting the aggregate should fastforward the aggregate in the cache.
        app.repository.get(aggregate.id, self.MyAggregate)
        self.assertEqual(aggregate, app.repository.cache.get(aggregate.id))

    def test_check_aggregate_fastforwarding_nonblocking(self) -> None:
        env = {
            "AGGREGATE_CACHE_MAXSIZE": "10",
            "AGGREGATE_CACHE_FASTFORWARD_SKIPPING": "y",
        }
        env.update(self.env)
        self._check_aggregate_fastforwarding_during_contention(env)

    def test_check_aggregate_fastforwarding_blocking(self) -> None:
        env = {"AGGREGATE_CACHE_MAXSIZE": "10"}
        env.update(self.env)
        self._check_aggregate_fastforwarding_during_contention(env)

    def _check_aggregate_fastforwarding_during_contention(self, env: EnvType) -> None:
        app = pydantic.AggregatesApplication(env=env)

        self.assertEqual(len(app.repository._fastforward_locks_inuse), 0)

        # Create one aggregate.
        original_aggregate = self.MyAggregate()
        app.save(original_aggregate)
        obj_ids = set()

        # Prime the cache.
        app.repository.get(original_aggregate.id, self.MyAggregate)

        # Remember the aggregate ID.
        aggregate_id = original_aggregate.id

        stopped = Event()
        errors: list[BaseException] = []
        successful_thread_ids = set()

        def trigger_save_get_check() -> None:
            while not stopped.is_set():
                try:
                    # Get the aggregate.
                    aggregate = app.repository.get(aggregate_id, self.MyAggregate)
                    original_version = aggregate.version

                    # Try to record a new event.
                    aggregate.trigger_event(self.MyAggregate.Next)
                    # Give other threads a chance.
                    try:
                        app.save(aggregate)
                    except IntegrityError:
                        # Start again if we didn't record a new event.
                        # print("Got integrity error")
                        sleep(0.001)
                        continue

                    # Get the aggregate from the cache.
                    assert app.repository.cache is not None
                    cached: Any = app.repository.cache.get(aggregate_id)
                    obj_ids.add(id(cached))

                    if len(obj_ids) > 1:
                        stopped.set()
                        continue

                    # Fast-forward the cached aggregate.
                    fastforwarded = app.repository.get(aggregate_id, self.MyAggregate)

                    # Check cached aggregate was fast-forwarded with recorded event.
                    if fastforwarded.version < original_version:
                        try:
                            self.fail(
                                f"Failed to fast-forward at version {original_version}"
                            )
                        except AssertionError as e:
                            errors.append(e)
                            stopped.set()
                            continue

                    # Monitor number of threads getting involved.
                    thread_id = get_ident()
                    successful_thread_ids.add(thread_id)

                    # print("Version:", aggregate.version, thread_id)

                    # See if we have done enough.
                    if len(successful_thread_ids) > 10 and aggregate.version >= 25:
                        stopped.set()
                        continue

                    sleep(0.0001)
                    # sleep(0.001)
                except BaseException as e:
                    errors.append(e)
                    stopped.set()
                    print(traceback.format_exc())
                    raise

        executor = ThreadPoolExecutor(max_workers=100)
        futures = []
        for _ in range(100):
            f = executor.submit(trigger_save_get_check)
            futures.append(f)

        # Run for three seconds.
        stopped.wait(timeout=10)
        for f in futures:
            f.result()
        # print("Got all results, shutting down executor")
        executor.shutdown()

        try:
            if errors:
                raise errors[0]
            if len(obj_ids) > 1:
                self.fail(f"More than one instance used in the cache: {len(obj_ids)}")
            if len(successful_thread_ids) < 3:
                self.fail("Insufficient sharing across contentious threads")

            final_aggregate = app.repository.get(aggregate_id, self.MyAggregate)
            # print("Final aggregate version:", final_aggregate.version)
            if final_aggregate.version < 25:
                self.fail(f"Insufficient version increment: {final_aggregate.version}")

            self.assertEqual(len(app.repository._fastforward_locks_inuse), 0)

        finally:
            # print("Closing application")
            app.close()

    def test_application_with_cached_aggregates_not_fastforward(self) -> None:
        env = {
            "AGGREGATE_CACHE_MAXSIZE": "10",
            "AGGREGATE_CACHE_FASTFORWARD": "f",
        }
        env.update(self.env)
        app = pydantic.AggregatesApplication(env=env)
        aggregate1 = self.MyAggregate()
        app.save(aggregate1)
        aggregate_id = aggregate1.id

        # Should put the aggregate in the cache.
        assert app.repository.cache is not None  # for mypy
        self.assertEqual(aggregate1, app.repository.cache.get(aggregate_id))
        app.repository.get(aggregate_id, self.MyAggregate)
        self.assertEqual(aggregate1, app.repository.cache.get(aggregate_id))

        aggregate2 = self.MyAggregate()
        aggregate2.id = aggregate_id
        aggregate2.trigger_event(self.MyAggregate.Next)

        # This will replace object in cache.
        app.save(aggregate2)

        self.assertEqual(aggregate2.version, aggregate1.version + 1)
        aggregate3 = app.repository.get(aggregate_id, self.MyAggregate)
        self.assertEqual(aggregate3.version, aggregate3.version)
        self.assertEqual(id(aggregate3.version), id(aggregate3.version))

        # This will mess things up because the cache has a stale aggregate.
        aggregate3.trigger_event(self.MyAggregate.Next)
        app.events.put(aggregate3.collect_triggered_events())

        # And so using the aggregate to record new events will cause an IntegrityError.
        aggregate4 = app.repository.get(aggregate_id, self.MyAggregate)
        aggregate4.trigger_event(self.MyAggregate.Next)
        with self.assertRaises(IntegrityError):
            app.save(aggregate4)

    def test_application_with_deepcopy_from_cache_arg(self) -> None:
        env = {
            "AGGREGATE_CACHE_MAXSIZE": "10",
        }
        env.update(self.env)
        app = pydantic.AggregatesApplication(env=env)
        aggregate = self.MyAggregate()
        app.save(aggregate)
        self.assertEqual(aggregate.version, 1)
        reconstructed = app.repository.get(aggregate.id, self.MyAggregate)
        reconstructed.version = 101
        assert app.repository.cache is not None  # for mypy
        self.assertEqual(app.repository.cache.get(aggregate.id).version, 1)
        cached = app.repository.get(
            aggregate.id, GenericAggregate, deepcopy_from_cache=False
        )
        cached.version = 101
        self.assertEqual(app.repository.cache.get(aggregate.id).version, 101)

    def test_application_with_deepcopy_from_cache_attribute(self) -> None:
        env = {
            "AGGREGATE_CACHE_MAXSIZE": "10",
        }
        env.update(self.env)
        app = pydantic.AggregatesApplication(env=env)
        aggregate = self.MyAggregate()
        app.save(aggregate)
        self.assertEqual(aggregate.version, 1)
        reconstructed = app.repository.get(aggregate.id, self.MyAggregate)
        reconstructed.version = 101
        assert app.repository.cache is not None  # for mypy
        self.assertEqual(app.repository.cache.get(aggregate.id).version, 1)
        app.repository.deepcopy_from_cache = False
        cached = app.repository.get(aggregate.id, self.MyAggregate)
        cached.version = 101
        self.assertEqual(app.repository.cache.get(aggregate.id).version, 101)

    # def test_application_log(self) -> None:
    #     # Check the old 'log' attribute presents the 'notification log' object.
    #     app = pydantic.Application[Decision](env=self.env)
    #
    #     # Verify deprecation warning.
    #     with warnings.catch_warnings(record=True) as w:
    #         self.assertIs(app.log, app.notification_log)
    #
    #     self.assertEqual(1, len(w))
    #     self.assertIs(w[-1].category, DeprecationWarning)
    #     self.assertIn(
    #         "'log' is deprecated, use 'notification_log' instead", str(w[-1].message)
    #     )


class TestBankAccountAggregatesApplications(TestCase):
    started_ats: ClassVar[dict[type[TestCase], datetime]] = {}
    counts: ClassVar[dict[type[TestCase], int]] = {}
    expected_factory_topic = "eventsourcing.popo:POPOStreamsFactory"

    def test_with_dataclasses(self) -> None:
        self._test_application(cls=BankAccountAggregatesWithDataclasses)

    def test_with_msgspec(self) -> None:
        self._test_application(cls=BankAccountAggregatesWithMsgspec)

    def test_with_pydantic(self) -> None:
        self._test_application(cls=BankAccountAggregatesWithPydantic)

    def _test_application[
        T: (
            BankAccountAggregatesWithDataclasses,
            BankAccountAggregatesWithMsgspec,
            BankAccountAggregatesWithPydantic,
        )
    ](
        self, cls: type[T]
    ) -> None:
        app = cls(env={"IS_SNAPSHOTTING_ENABLED": "y"})

        self.assertEqual(get_topic(type(app.factory)), self.expected_factory_topic)

        # Check AccountNotFound exception.
        with self.assertRaises(cls.AccountNotFoundError):
            app.get_account(str(uuid4()))

        # Open an account.
        account_id = app.open_account(
            full_name="Alice",
            email_address="alice@example.com",
        )

        # Check balance.
        self.assertEqual(
            app.get_balance(account_id),
            Decimal("0.00"),
        )

        # Credit the account.
        app.credit_account(account_id, Decimal("10.00"))

        # Check balance.
        self.assertEqual(
            app.get_balance(account_id),
            Decimal("10.00"),
        )

        app.credit_account(account_id, Decimal("25.00"))
        app.credit_account(account_id, Decimal("30.00"))

        # Check balance.
        self.assertEqual(
            app.get_balance(account_id),
            Decimal("65.00"),
        )

        # sleep(1)  # Added to make eventsourcing-axon tests work.
        section = app.notification_log["1,10"]
        self.assertEqual(len(section.items), 4)

        # Take snapshot (specify version).
        app.snapshot_account(
            account_id,
            version=GenericAggregate.INITIAL_VERSION + 1,
        )

        assert app.snapshots is not None  # for mypy
        snapshots = list(app.snapshots.get(account_id))
        self.assertEqual(len(snapshots), 1)
        self.assertEqual(
            snapshots[0].stream_position, GenericAggregate.INITIAL_VERSION + 1
        )

        from_snapshot1 = app.get_account(
            account_id,
            version=GenericAggregate.INITIAL_VERSION + 2,
        )
        self.assertEqual(from_snapshot1.version, GenericAggregate.INITIAL_VERSION + 2)
        self.assertEqual(from_snapshot1.balance, Decimal("35.00"))

        # Take snapshot (don't specify version).
        app.snapshot_account(account_id)
        assert app.snapshots is not None  # for mypy
        snapshots = list(app.snapshots.get(account_id))
        self.assertEqual(len(snapshots), 2)
        self.assertEqual(
            snapshots[0].stream_position, GenericAggregate.INITIAL_VERSION + 1
        )
        self.assertEqual(
            snapshots[1].stream_position, GenericAggregate.INITIAL_VERSION + 3
        )

        from_snapshot2 = app.get_account(account_id)
        self.assertEqual(from_snapshot2.version, GenericAggregate.INITIAL_VERSION + 3)
        self.assertEqual(from_snapshot2.balance, Decimal("65.00"))


class BankAccountAggregatesWithPydantic(pydantic.AggregatesApplication):
    is_snapshotting_enabled = True

    def open_account(self, full_name: str, email_address: str) -> str:
        account = BankAccountAggregateWithPydantic.open(
            full_name=full_name,
            email_address=email_address,
        )
        self.save(account)
        return account.id

    def credit_account(self, account_id: str, amount: Decimal) -> None:
        account = self.get_account(account_id)
        account.append_transaction(amount)
        self.save(account)

    def get_balance(self, account_id: str) -> Decimal:
        account = self.get_account(account_id)
        return account.balance

    def get_account(
        self, account_id: str, version: int | None = None
    ) -> BankAccountAggregateWithPydantic:
        try:
            aggregate = self.repository.get(
                account_id, BankAccountAggregateWithPydantic, version=version
            )
        except NotFoundError:
            raise self.AccountNotFoundError(account_id) from None
        else:
            assert isinstance(aggregate, BankAccountAggregateWithPydantic)
            return aggregate

    def snapshot_account(self, account_id: str, *, version: int | None = None) -> None:
        self.take_snapshot(
            account_id, BankAccountAggregateWithPydantic, version=version
        )

    class AccountNotFoundError(Exception):
        pass


class BankAccountAggregatesWithDataclasses(dataclasses.AggregatesApplication):
    is_snapshotting_enabled = True

    def open_account(self, full_name: str, email_address: str) -> str:
        account = BankAccountAggregateWithDataclasses.open(
            full_name=full_name,
            email_address=email_address,
        )
        self.save(account)
        return account.id

    def credit_account(self, account_id: str, amount: Decimal) -> None:
        account = self.get_account(account_id)
        account.append_transaction(amount)
        self.save(account)

    def get_balance(self, account_id: str) -> Decimal:
        account = self.get_account(account_id)
        return account.balance

    def get_account(
        self, account_id: str, *, version: int | None = None
    ) -> BankAccountAggregateWithDataclasses:
        try:
            aggregate = self.repository.get(
                account_id, BankAccountAggregateWithDataclasses, version=version
            )
        except NotFoundError:
            raise self.AccountNotFoundError(account_id) from None
        else:
            assert isinstance(aggregate, BankAccountAggregateWithDataclasses)
            return aggregate

    def snapshot_account(self, account_id: str, *, version: int | None = None) -> None:
        self.take_snapshot(
            account_id, BankAccountAggregateWithDataclasses, version=version
        )

    class AccountNotFoundError(Exception):
        pass


class BankAccountAggregatesWithMsgspec(msgspec.AggregatesApplication):
    is_snapshotting_enabled = True

    def open_account(self, full_name: str, email_address: str) -> str:
        account = BankAccountAggregateWithMsgspec.open(
            full_name=full_name,
            email_address=email_address,
        )
        self.save(account)
        return account.id

    def credit_account(self, account_id: str, amount: Decimal) -> None:
        account = self.get_account(account_id)
        account.append_transaction(amount)
        self.save(account)

    def get_balance(self, account_id: str) -> Decimal:
        account = self.get_account(account_id)
        return account.balance

    def get_account(
        self, account_id: str, *, version: int | None = None
    ) -> BankAccountAggregateWithMsgspec:
        try:
            aggregate = self.repository.get(
                account_id, BankAccountAggregateWithMsgspec, version=version
            )
        except NotFoundError:
            raise self.AccountNotFoundError(account_id) from None
        else:
            assert isinstance(aggregate, BankAccountAggregateWithMsgspec)
            return aggregate

    def snapshot_account(self, account_id: str, *, version: int | None = None) -> None:
        self.take_snapshot(account_id, BankAccountAggregateWithMsgspec, version=version)

    class AccountNotFoundError(Exception):
        pass
