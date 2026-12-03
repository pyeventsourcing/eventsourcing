from __future__ import annotations

import multiprocessing
import multiprocessing.synchronize
import traceback
from threading import Thread
from typing import Any, ClassVar, override
from uuid import uuid4

from psycopg.sql import SQL, Identifier
from sphinx import TYPE_CHECKING

from eventsourcing.errors import OperationalError
from eventsourcing.msgspec import AggregatesApplication
from eventsourcing.persistence.streams import InfrastructureFactory
from eventsourcing.postgres import (
    PostgresDatastore,
    PostgresTrackingRecorder,
)
from eventsourcing.projection import run_application_policy, run_read_model
from eventsourcing.tests.postgres_utils import drop_tables, pg_close_all_connections
from eventsourcing.tests.projection import (
    AggregatesToAggregatesTestCase,
    AggregatesToReadModelTestCase,
    CounterAggregatesApplication,
    DcbToDcbTestCase,
    DcbToReadModelTestCase,
    SpannerThrownError,
    StudentAggregate,
    StudentAnalyticsReadModel,
    StudentAnalyticsReadModelPolicy,
    StudentAnalyticsReadModelTestCase,
    StudentNameChanged,
    StudentRegistered,
)
from eventsourcing.utils import Environment

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from eventsourcing.persistence.common import (
        Tracking,
    )


class StudentAnalyticsReadModelWithPostgres(
    PostgresTrackingRecorder, StudentAnalyticsReadModel
):
    _created_event_counter_name = "CREATED_EVENTS"
    _subsequent_event_counter_name = "SUBSEQUENT_EVENTS"

    def __init__(
        self,
        datastore: PostgresDatastore,
        **kwargs: Any,
    ):
        super().__init__(datastore, **kwargs)
        assert self.tracking_table_name.endswith("_tracking")  # Because we replace it.
        self.counters_table_name = self.tracking_table_name.replace("_tracking", "")
        self.check_identifier_length(self.counters_table_name)
        self.sql_create_statements.append(
            SQL(
                "CREATE TABLE IF NOT EXISTS {0}.{1} ("
                "counter_name text, "
                "counter bigint, "
                "PRIMARY KEY "
                "(counter_name))"
            ).format(
                Identifier(self.datastore.schema),
                Identifier(self.counters_table_name),
            )
        )

        self.select_counter_statement = SQL(
            "SELECT counter FROM {0}.{1} WHERE counter_name=%s"
        ).format(
            Identifier(self.datastore.schema),
            Identifier(self.counters_table_name),
        )

        self.incr_counter_statement = SQL(
            "INSERT INTO {0}.{1} VALUES (%s, 1) "
            "ON CONFLICT (counter_name) DO UPDATE "
            "SET counter = {0}.{1}.counter + 1"
        ).format(
            Identifier(self.datastore.schema),
            Identifier(self.counters_table_name),
        )

    @override
    def get_student_registered_counter(self) -> int:
        return self._select_counter(self._created_event_counter_name)

    @override
    def get_student_name_changed_counter(self) -> int:
        return self._select_counter(self._subsequent_event_counter_name)

    @override
    def incr_student_registered_counter(self, tracking: Tracking) -> None:
        self._incr_counter(self._created_event_counter_name, tracking)

    @override
    def incr_student_name_changed_counter(self, tracking: Tracking) -> None:
        self._incr_counter(self._subsequent_event_counter_name, tracking)

    def _select_counter(self, name: str) -> int:
        with self.datastore.transaction(commit=False) as curs:
            curs.execute(
                query=self.select_counter_statement,
                params=(name,),
                prepare=True,
            )
            fetchone = curs.fetchone()
            return fetchone["counter"] if fetchone else 0

    def _incr_counter(self, name: str, tracking: Tracking) -> None:
        with self.datastore.transaction(commit=True) as curs:
            self._insert_tracking(curs, tracking)
            curs.execute(
                query=self.incr_counter_statement,
                params=(name,),
                prepare=True,
            )


class TestStudentAnalyticsReadModelWithPostgres(StudentAnalyticsReadModelTestCase):
    expected_factory_topic = "eventsourcing.postgres:PostgresFactory"

    @override
    def setUp(self) -> None:
        self.factory = self.enterContext(
            InfrastructureFactory[StudentAnalyticsReadModel].construct(
                Environment(
                    env={
                        "PERSISTENCE_MODULE": "eventsourcing.postgres",
                        "POSTGRES_DBNAME": "eventsourcing",
                        "POSTGRES_HOST": "127.0.0.1",
                        "POSTGRES_PORT": "5432",
                        "POSTGRES_USER": "eventsourcing",
                        "POSTGRES_PASSWORD": "eventsourcing",
                        "POSTGRES_SCHEMA": "public",
                    }
                )
            )
        )

    @override
    def tearDown(self) -> None:
        drop_tables()

    @override
    def construct_read_model(self) -> StudentAnalyticsReadModel:
        return self.factory.tracking_recorder(StudentAnalyticsReadModelWithPostgres)


class TestAggregatesToReadModelWithPostgres(
    AggregatesToReadModelTestCase[StudentAnalyticsReadModelWithPostgres]
):
    read_model_class = StudentAnalyticsReadModelWithPostgres
    env: ClassVar[dict[str, str]] = {
        "PERSISTENCE_MODULE": "eventsourcing.postgres",
        "POSTGRES_DBNAME": "eventsourcing",
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5432",
        "POSTGRES_USER": "eventsourcing",
        "POSTGRES_PASSWORD": "eventsourcing",
    }

    @override
    def setUp(self) -> None:
        drop_tables()
        super().setUp()

    @override
    def tearDown(self) -> None:
        super().tearDown()
        drop_tables()

    @override
    def test_event_counters_projection(self) -> None:
        super().test_event_counters_projection()

        # Resume....
        # Construct separate instances of "write model" and "read model".
        with (
            run_read_model(
                upstream=AggregatesApplication(env=self.env),
                policy=StudentAnalyticsReadModelPolicy.construct(
                    read_model_class=self.read_model_class,
                    env=self.env,
                ),
            ),
            AggregatesApplication(env=self.env) as write_model,
            InfrastructureFactory[StudentAnalyticsReadModel].construct(
                environment=Environment(
                    name=StudentAnalyticsReadModelPolicy.read_model_name, env=self.env
                )
            ) as factory,
        ):

            # Construct separate instance of "read model".
            read_model = factory.tracking_recorder(self.read_model_class)

            # Write some events.
            aggregate = StudentAggregate(student_id=str(uuid4()))
            aggregate.change_name()
            aggregate.change_name()
            notification_id = write_model.save(aggregate)

            # Wait for events to be processed.
            read_model.wait(
                context_name=write_model.context_name,
                notification_id=notification_id,
            )

            # Query the read model.
            self.assertEqual(read_model.get_student_registered_counter(), 3)
            self.assertEqual(read_model.get_student_name_changed_counter(), 6)

            # Write some more events.
            aggregate = StudentAggregate(student_id=str(uuid4()))
            aggregate.change_name()
            aggregate.change_name()
            notification_id = write_model.save(aggregate)

            # Wait for events to be processed.
            read_model.wait(
                context_name=write_model.context_name,
                notification_id=notification_id,
            )

            # Query the read model.
            self.assertEqual(read_model.get_student_registered_counter(), 4)
            self.assertEqual(read_model.get_student_name_changed_counter(), 8)

    @override
    def test_run_forever_raises_projection_error(self) -> None:
        super().test_run_forever_raises_projection_error()

        # Resume...
        with run_read_model(
            upstream=AggregatesApplication(env=self.env),
            policy=StudentAnalyticsReadModelPolicy.construct(
                read_model_class=self.read_model_class,
                env=self.env,
            ),
        ) as p:

            # Construct separate instance of "write model".
            write_model = AggregatesApplication(env=self.env)

            # Construct separate instance of "read model".
            factory: InfrastructureFactory[PostgresTrackingRecorder] = (
                InfrastructureFactory.construct(
                    environment=Environment(
                        name=StudentAnalyticsReadModelPolicy.read_model_name,
                        env=self.env,
                    )
                )
            )
            read_model = factory.tracking_recorder(self.read_model_class)

            # Still terminates with projection error.
            with self.assertRaises(SpannerThrownError):
                p.run_forever(timeout=5)

            # Wait times out (event has not been processed).
            with self.assertRaises(TimeoutError):
                read_model.wait(
                    context_name=write_model.context_name,
                    notification_id=write_model.recorder.max_notification_id(),
                )


class TestDcbToReadModelWithPostgres(DcbToReadModelTestCase):
    read_model_class: type[StudentAnalyticsReadModel] = (
        StudentAnalyticsReadModelWithPostgres
    )

    @override
    def setUp(self) -> None:
        drop_tables()
        super().setUp()

    @override
    def build_env(self) -> dict[str, str]:
        return {
            "PERSISTENCE_MODULE": "eventsourcing.postgres.dcb",
            "POSTGRES_DBNAME": "eventsourcing",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "5432",
            "POSTGRES_USER": "eventsourcing",
            "POSTGRES_PASSWORD": "eventsourcing",
            f"{StudentAnalyticsReadModelPolicy.read_model_name.upper()}"
            f"_PERSISTENCE_MODULE": "eventsourcing.postgres",
        }

    @override
    def tearDown(self) -> None:
        super().tearDown()
        drop_tables()


class TestAggregatesToAggregatesWithPostgres(AggregatesToAggregatesTestCase):
    env: ClassVar[dict[str, str]] = {
        "PERSISTENCE_MODULE": "eventsourcing.postgres",
        "POSTGRES_DBNAME": "eventsourcing",
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5432",
        "POSTGRES_USER": "eventsourcing",
        "POSTGRES_PASSWORD": "eventsourcing",
    }

    @override
    def setUp(self) -> None:
        drop_tables()

    @override
    def tearDown(self) -> None:
        drop_tables()

    @override
    def test_event_sourced_projection(self) -> None:
        super().test_event_sourced_projection()

    def test_server_closes_connections_before_run_forever(self) -> None:
        with run_application_policy(
            upstream=AggregatesApplication(env=self.env),
            downstream=CounterAggregatesApplication(env=self.env),
        ) as p:
            notification_id = p.upstream.save(StudentAggregate(student_id=str(uuid4())))
            p.wait(notification_id)
            self.assertEqual(1, p.downstream.get_count(StudentRegistered))
            self.assertEqual(0, p.downstream.get_count(StudentNameChanged))

            pg_close_all_connections()

            with self.assertRaises(OperationalError) as cm:
                p.run_forever(timeout=1)

            self.assertIn("server closed the connection", str(cm.exception))

    def test_server_closes_connections_with_run_forever_in_thread(self) -> None:
        with run_application_policy(
            upstream=AggregatesApplication(env=self.env),
            downstream=CounterAggregatesApplication(env=self.env),
        ) as p:
            notification_id = p.upstream.save(StudentAggregate(student_id=str(uuid4())))
            p.wait(notification_id)
            self.assertEqual(1, p.downstream.get_count(StudentRegistered))
            self.assertEqual(0, p.downstream.get_count(StudentNameChanged))

            errors = []

            def thread_target() -> None:
                try:
                    p.run_forever(timeout=5)
                except BaseException as e:
                    errors.append(e)

            run_forever_thread = Thread(target=thread_target)
            run_forever_thread.start()

            pg_close_all_connections()

            run_forever_thread.join(timeout=1)
            self.assertFalse(run_forever_thread.is_alive())
            self.assertEqual(1, len(errors))
            self.assertIsInstance(errors[0], OperationalError)
            self.assertIn("server closed the connection", str(errors[0]))

    def test_server_closes_connections_with_projection_in_thread(self) -> None:
        app = AggregatesApplication(env=self.env)
        projection = CounterAggregatesApplication(env=self.env)

        errors = []

        def thread_target() -> None:
            with run_application_policy(
                upstream=AggregatesApplication(env=self.env),
                downstream=CounterAggregatesApplication(env=self.env),
            ) as p:
                try:
                    p.run_forever(timeout=5)
                except BaseException as e:
                    errors.append(e)

        projection_thread = Thread(target=thread_target)
        projection_thread.start()

        notification_id = app.save(StudentAggregate(student_id=str(uuid4())))
        projection.recorder.wait(app.environment.name, notification_id)
        self.assertEqual(1, projection.get_count(StudentRegistered))
        self.assertEqual(0, projection.get_count(StudentNameChanged))

        pg_close_all_connections()

        projection_thread.join(timeout=1)
        self.assertFalse(projection_thread.is_alive())
        self.assertEqual(1, len(errors))
        self.assertIsInstance(errors[0], OperationalError)
        self.assertIn("server closed the connection", str(errors[0]))

    @staticmethod
    def run_projection(
        projection_started: multiprocessing.synchronize.Event,
        projection_errored: multiprocessing.synchronize.Event,
        projection_stopped: multiprocessing.synchronize.Event,
    ) -> None:
        try:
            with run_application_policy(
                upstream=AggregatesApplication(
                    env=TestAggregatesToAggregatesWithPostgres.env
                ),
                downstream=CounterAggregatesApplication(
                    env=TestAggregatesToAggregatesWithPostgres.env
                ),
            ) as p:
                projection_started.set()
                p.run_forever(timeout=5)
        except BaseException:
            projection_errored.set()
            raise
        finally:
            projection_stopped.set()

    class MonitoredProcess(multiprocessing.Process):
        def __init__(
            self,
            group: None = None,
            target: Callable[..., object] | None = None,
            name: str | None = None,
            args: Iterable[Any] = (),
            kwargs: Mapping[str, Any] | None = None,
            *,
            daemon: bool | None = None,
        ) -> None:
            super().__init__(group, target, name, args, kwargs or {}, daemon=daemon)
            self._parent_conn, self._child_conn = multiprocessing.Pipe()
            self._child_error: tuple[BaseException, str] | None = None

        @override
        def run(self) -> None:
            try:
                super().run()
                self._child_conn.send((None, None))
            except BaseException as e:
                tb = traceback.format_exc()
                self._child_conn.send((e, tb))

        @property
        def error(self) -> tuple[BaseException, str] | None:
            if self._parent_conn.poll():
                self._child_error = self._parent_conn.recv()
            return self._child_error

    def test_server_closes_connections_with_projection_in_subprocess(self) -> None:
        projection_started = multiprocessing.Event()
        projection_errored = multiprocessing.Event()
        projection_stopped = multiprocessing.Event()

        with (
            AggregatesApplication(env=self.env) as app,
            CounterAggregatesApplication(env=self.env) as projection,
        ):

            projection_process = self.MonitoredProcess(
                target=self.run_projection,
                args=(projection_started, projection_errored, projection_stopped),
            )
            projection_process.start()

            notification_id = app.save(StudentAggregate(student_id=str(uuid4())))
            projection.recorder.wait(app.environment.name, notification_id)
            self.assertEqual(1, projection.get_count(StudentRegistered))
            self.assertEqual(0, projection.get_count(StudentNameChanged))

            self.assertTrue(projection_started.wait(timeout=1))

            pg_close_all_connections()

            projection_process.join(timeout=10)
            self.assertFalse(projection_process.is_alive())
            process_error = projection_process.error
            self.assertIsNotNone(process_error)
            assert process_error is not None  # for mypy
            exception, _ = process_error
            self.assertIsInstance(exception, OperationalError)
            self.assertIn("server closed the connection", str(exception))
            self.assertTrue(projection_errored.is_set())
            self.assertTrue(projection_stopped.is_set())


class TestDcbToDcbWithPostgres(DcbToDcbTestCase):
    @override
    def setUp(self) -> None:
        drop_tables()
        super().setUp()

    @override
    def build_env(self) -> dict[str, str]:
        return {
            "PERSISTENCE_MODULE": "eventsourcing.postgres.dcb",
            "POSTGRES_DBNAME": "eventsourcing",
            "POSTGRES_HOST": "127.0.0.1",
            "POSTGRES_PORT": "5432",
            "POSTGRES_USER": "eventsourcing",
            "POSTGRES_PASSWORD": "eventsourcing",
        }

    @override
    def tearDown(self) -> None:
        drop_tables()


del AggregatesToReadModelTestCase
del StudentAnalyticsReadModelTestCase
del AggregatesToAggregatesTestCase
del DcbToDcbTestCase
del DcbToReadModelTestCase
