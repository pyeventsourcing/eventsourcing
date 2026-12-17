from __future__ import annotations

import contextlib
import hashlib
from threading import Event, Thread
from typing import TYPE_CHECKING, Any, NamedTuple, override

import psycopg
from psycopg.sql import SQL, Identifier
from psycopg.types.json import Jsonb

from eventsourcing.domain import NIL_UUID
from eventsourcing.errors import InterfaceError, OperationalError, ProgrammingError
from eventsourcing.persistence.streams import (
    AbstractAggregateRecorder,
    AbstractApplicationRecorder,
    AbstractProcessRecorder,
    ListenNotifyApplicationRecorderSubscription,
    Notification,
    StreamEvent,
    StreamsInfrastructureFactory,
)
from eventsourcing.postgres.common import (
    BasePostgresFactory,
    PostgresDatastore,
    PostgresRecorder,
    PostgresTrackingRecorder,
)
from eventsourcing.utils import resolve_topic, retry

if TYPE_CHECKING:
    from collections.abc import Sequence
    from uuid import UUID

    from psycopg import Cursor
    from psycopg.abc import Query
    from psycopg.rows import DictRow

    from eventsourcing.persistence.common import (
        TrackingInfo,
    )


def _derive_identifier(base: str, suffix: str) -> str:
    name = f"{base}{suffix}"
    if len(name) <= PostgresRecorder.MAX_IDENTIFIER_LEN:
        return name
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:8]
    prefix_len = PostgresRecorder.MAX_IDENTIFIER_LEN - len(suffix) - len(digest) - 1
    return f"{base[:prefix_len]}_{digest}{suffix}"


class PgStreamEvent(NamedTuple):
    stream_id: str
    stream_position: int
    topic: str
    state: bytes
    event_id: UUID
    metadata: dict[str, str]


class PostgresAggregateRecorder(PostgresRecorder, AbstractAggregateRecorder):
    """
    PostgreSQL recorder for aggregate event streams.
    """

    def __init__(
        self,
        datastore: PostgresDatastore,
        *,
        events_table_name: str = "stored_events",
    ):
        super().__init__(datastore)
        self.check_identifier_length(events_table_name)
        self.events_table_name = events_table_name
        # Index names can't be qualified names, but
        # are created in the same schema as the table.
        self.notification_id_index_name = _derive_identifier(
            self.events_table_name, "_notification_id_idx"
        )

        self.stored_event_type_name = "stored_event"
        self.datastore.db_type_names.add(self.stored_event_type_name)
        self.datastore.register_type_adapters()
        self.create_table_statement_index = len(self.sql_create_statements)
        self.sql_create_statements.append(
            SQL(
                "CREATE TABLE IF NOT EXISTS {schema}.{table} ("
                "stream_id text NOT NULL, "
                "stream_position bigint NOT NULL, "
                "topic text, "
                "state bytea, "
                "event_id uuid, "
                "metadata jsonb, "
                "PRIMARY KEY "
                "(stream_id, stream_position)) "
                "WITH ("
                "    autovacuum_enabled = true,"
                "    autovacuum_vacuum_threshold = 100000000,"
                "    autovacuum_vacuum_scale_factor = 0.5,"
                "    autovacuum_analyze_threshold = 1000,"
                "    autovacuum_analyze_scale_factor = 0.01"
                ")"
            ).format(
                schema=Identifier(self.datastore.schema),
                table=Identifier(self.events_table_name),
            )
        )

        self.insert_events_statement = SQL(
            "    INSERT INTO {schema}.{table} AS t ("
            "        stream_id,"
            "        stream_position,"
            "        topic,"
            "        state,"
            "        event_id,"
            "        metadata"
            "    )"
            "    SELECT"
            "        stream_id,"
            "        stream_position,"
            "        topic,"
            "        state,"
            "        event_id,"
            "        metadata"
            "    FROM unnest(%s::{schema}.{stored_event_type}[])"
        ).format(
            schema=Identifier(self.datastore.schema),
            table=Identifier(self.events_table_name),
            stored_event_type=Identifier(self.stored_event_type_name),
        )

        self.select_events_statement = SQL(
            "SELECT * FROM {schema}.{table} WHERE stream_id = %s"
        ).format(
            schema=Identifier(self.datastore.schema),
            table=Identifier(self.events_table_name),
        )

        self.lock_table_statements: list[Query] = []

        self.sql_create_statements.append(
            SQL(
                "CREATE TYPE {schema}.{name} "
                "AS (stream_id text, "
                "stream_position bigint, "
                "topic text, "
                "state bytea, "
                "event_id uuid, "
                "metadata jsonb)"
            ).format(
                schema=Identifier(self.datastore.schema),
                name=Identifier(self.stored_event_type_name),
            )
        )

    def construct_pg_stored_event(
        self,
        stream_id: str,
        stream_position: int,
        topic: str,
        state: bytes,
        event_id: UUID,
        metadata: dict[str, str],
    ) -> PgStreamEvent:
        try:
            return self.datastore.psycopg_python_types[self.stored_event_type_name](
                stream_id,
                stream_position,
                topic,
                state,
                event_id,
                Jsonb(metadata),
            )
        except KeyError:
            msg = f"Composite type '{self.stored_event_type_name}' not found"
            raise ProgrammingError(msg) from None

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def insert_events(
        self, stored_events: Sequence[StreamEvent], **kwargs: Any
    ) -> int | None:
        # Only do something if there is something to do.
        if len(stored_events) > 0:
            with self.datastore.get_connection() as conn, conn.cursor() as curs:
                assert conn.autocommit
                self._insert_stored_events(curs, stored_events, **kwargs)
        return None

    def _insert_stored_events(
        self,
        curs: Cursor[DictRow],
        stored_events: Sequence[StreamEvent],
        **_: Any,
    ) -> None:
        # Construct composite type.
        pg_stored_events = [
            self.construct_pg_stored_event(
                stored_event.stream_id,
                stored_event.stream_position,
                stored_event.topic,
                stored_event.state,
                stored_event.event_id,
                stored_event.metadata,
            )
            for stored_event in stored_events
        ]
        # Insert events.
        curs.execute(
            query=self.insert_events_statement,
            params=(pg_stored_events,),
        )

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def select_events(
        self,
        stream_id: str,
        *,
        gt: int | None = None,
        lte: int | None = None,
        desc: bool = False,
        limit: int | None = None,
    ) -> Sequence[StreamEvent]:
        statement = self.select_events_statement
        params: list[Any] = [stream_id]
        if gt is not None:
            params.append(gt)
            statement += SQL(" AND stream_position > %s")
        if lte is not None:
            params.append(lte)
            statement += SQL(" AND stream_position <= %s")
        statement += SQL(" ORDER BY stream_position")
        if desc is False:
            statement += SQL(" ASC")
        else:
            statement += SQL(" DESC")
        if limit is not None:
            params.append(limit)
            statement += SQL(" LIMIT %s")

        with self.datastore.get_connection() as conn, conn.cursor() as curs:
            curs.execute(statement, params, prepare=True)
            return [
                StreamEvent(
                    stream_id=row["stream_id"],
                    stream_position=row["stream_position"],
                    topic=row["topic"],
                    state=bytes(row["state"]),
                    event_id=row["event_id"] or NIL_UUID,
                    metadata=row["metadata"] or {},
                )
                for row in curs.fetchall()
            ]


class PostgresApplicationRecorder(
    PostgresAggregateRecorder, AbstractApplicationRecorder
):
    """
    PostgreSQL recorder for application event streams and notifications.
    """

    def __init__(
        self,
        datastore: PostgresDatastore,
        *,
        events_table_name: str = "stored_events",
    ):
        super().__init__(datastore, events_table_name=events_table_name)
        self.sql_create_statements[self.create_table_statement_index] = SQL(
            "CREATE TABLE IF NOT EXISTS {schema}.{table} ("
            "stream_id text NOT NULL, "
            "stream_position bigint NOT NULL, "
            "topic text, "
            "state bytea, "
            "event_id uuid, "
            "metadata jsonb, "
            "notification_id bigserial, "
            "PRIMARY KEY "
            "(stream_id, stream_position)) "
            "WITH ("
            "    autovacuum_enabled = true,"
            "    autovacuum_vacuum_threshold = 100000000,"
            "    autovacuum_vacuum_scale_factor = 0.5,"
            "    autovacuum_analyze_threshold = 1000,"
            "    autovacuum_analyze_scale_factor = 0.01"
            ")"
        ).format(
            schema=Identifier(self.datastore.schema),
            table=Identifier(self.events_table_name),
        )

        self.sql_create_statements.append(
            SQL(
                "CREATE UNIQUE INDEX IF NOT EXISTS {index} "
                "ON {schema}.{table} (notification_id ASC);"
            ).format(
                index=Identifier(self.notification_id_index_name),
                schema=Identifier(self.datastore.schema),
                table=Identifier(self.events_table_name),
            )
        )

        self.channel_name = self.events_table_name.replace(".", "_")
        self.insert_events_statement += SQL(" RETURNING notification_id")

        self.max_notification_id_statement = SQL(
            "SELECT MAX(notification_id) FROM {schema}.{table}"
        ).format(
            schema=Identifier(self.datastore.schema),
            table=Identifier(self.events_table_name),
        )

        self.lock_table_statements = [
            SQL("SET LOCAL lock_timeout = '{0}s'").format(self.datastore.lock_timeout),
            SQL("LOCK TABLE {0}.{1} IN EXCLUSIVE MODE").format(
                Identifier(self.datastore.schema),
                Identifier(self.events_table_name),
            ),
        ]

        self.pg_function_name_insert_events = _derive_identifier(
            self.events_table_name, "_insert_events"
        )
        self.sql_invoke_pg_function_insert_events = SQL(
            "SELECT * FROM {schema}.{insert_events}((%s))"
        ).format(
            schema=Identifier(self.datastore.schema),
            insert_events=Identifier(self.pg_function_name_insert_events),
        )

        self.sql_create_pg_function_insert_events = SQL(
            "CREATE OR REPLACE FUNCTION "
            "{schema}.{insert_events}(events {schema}.{event}[]) "
            "RETURNS SETOF bigint "
            "LANGUAGE plpgsql "
            "AS "
            "$BODY$"
            "BEGIN"
            "    IF COALESCE(cardinality(events), 0) = 0 THEN"
            "        RETURN;"
            "    END IF;"
            "    SET LOCAL lock_timeout = '{lock_timeout}s';"
            "    LOCK TABLE {schema}.{table} IN EXCLUSIVE MODE;"
            "    NOTIFY {channel};"
            "    RETURN QUERY"
            "    INSERT INTO {schema}.{table} AS t ("
            "        stream_id,"
            "        stream_position,"
            "        topic,"
            "        state,"
            "        event_id,"
            "        metadata"
            "    )"
            "    SELECT"
            "        stream_id,"
            "        stream_position,"
            "        topic,"
            "        state,"
            "        event_id,"
            "        metadata"
            "    FROM unnest(events)"
            "    RETURNING notification_id;"
            "END;"
            "$BODY$"
        ).format(
            insert_events=Identifier(self.pg_function_name_insert_events),
            lock_timeout=self.datastore.lock_timeout,
            channel=Identifier(self.channel_name),
            event=Identifier(self.stored_event_type_name),
            schema=Identifier(self.datastore.schema),
            table=Identifier(self.events_table_name),
        )
        self.create_insert_function_statement_index = len(self.sql_create_statements)
        self.sql_create_statements.append(self.sql_create_pg_function_insert_events)

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def insert_events(
        self, stored_events: Sequence[StreamEvent], **kwargs: Any
    ) -> int | None:
        if self.datastore.enable_db_functions:
            return self._insert_events_with_db_function(stored_events, **kwargs)

        exc: Exception | None = None
        notification_id: int | None = None
        with self.datastore.get_connection() as conn:
            with conn.pipeline() as pipeline, conn.transaction():
                # Do other things first, so they can be pipelined too.
                with conn.cursor() as curs:
                    self._insert_events(curs, stored_events, **kwargs)
                # Then use a different cursor for the executemany() call.
                if len(stored_events) > 0:
                    with conn.cursor() as curs:
                        try:
                            self._insert_stored_events(curs, stored_events, **kwargs)
                            # Sync now, so any uniqueness constraint violation causes an
                            # IntegrityError to be raised here, rather an InternalError
                            # being raised sometime later e.g. when commit() is called.
                            pipeline.sync()
                            notification_ids = self._fetch_ids_after_insert_events(
                                curs, stored_events, **kwargs
                            )
                            notification_id = (
                                notification_ids[-1] if notification_ids else None
                            )
                        except Exception as e:
                            # Avoid psycopg emitting a pipeline warning.
                            exc = e
            if exc:
                # Reraise exception after pipeline context manager has exited.
                raise exc
        return notification_id

    def _insert_events_with_db_function(
        self, stored_events: Sequence[StreamEvent], **_: Any
    ) -> int | None:
        pg_stored_events = [
            self.construct_pg_stored_event(
                stream_id=e.stream_id,
                stream_position=e.stream_position,
                topic=e.topic,
                state=e.state,
                event_id=e.event_id,
                metadata=e.metadata,
            )
            for e in stored_events
        ]
        with self.datastore.get_connection() as conn, conn.cursor() as curs:
            return self._execute_db_function_insert_events(curs, pg_stored_events)

    def _execute_db_function_insert_events(
        self,
        curs: Cursor[DictRow],
        pg_stored_events: Sequence[PgStreamEvent],
    ) -> int | None:
        curs.execute(
            self.sql_invoke_pg_function_insert_events,
            (pg_stored_events,),
            prepare=True,
        )
        notification_ids: Sequence[int] = [
            r[self.pg_function_name_insert_events] for r in curs.fetchall()
        ]
        return notification_ids[-1] if notification_ids else None

    def _insert_events(
        self,
        curs: Cursor[DictRow],
        stored_events: Sequence[StreamEvent],
        **_: Any,
    ) -> None:
        pass

    @override
    def _insert_stored_events(
        self,
        curs: Cursor[DictRow],
        stored_events: Sequence[StreamEvent],
        **kwargs: Any,
    ) -> None:
        self._lock_table(curs)
        self._notify_channel(curs)
        super()._insert_stored_events(curs, stored_events, **kwargs)

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def select_notifications(
        self,
        start: int | None,
        limit: int,
        stop: int | None = None,
        topics: Sequence[str] = (),
        *,
        inclusive_of_start: bool = True,
    ) -> Sequence[Notification]:
        """Returns a list of event notifications
        from 'start', limited by 'limit'.
        """
        params: list[int | str | Sequence[str]] = []
        statement = SQL("SELECT * FROM {schema}.{table}").format(
            schema=Identifier(self.datastore.schema),
            table=Identifier(self.events_table_name),
        )
        has_where = False
        if start is not None:
            statement += SQL(" WHERE")
            has_where = True
            params.append(start)
            if inclusive_of_start:
                statement += SQL(" notification_id>=%s")
            else:
                statement += SQL(" notification_id>%s")

        if stop is not None:
            if not has_where:
                has_where = True
                statement += SQL(" WHERE")
            else:
                statement += SQL(" AND")

            params.append(stop)
            statement += SQL(" notification_id <= %s")

        if topics:
            # Check sequence and ensure list of strings.
            assert isinstance(topics, (tuple, list)), topics
            topics = list(topics) if isinstance(topics, tuple) else topics
            assert all(isinstance(t, str) for t in topics), topics
            if not has_where:
                statement += SQL(" WHERE")
            else:
                statement += SQL(" AND")
            params.append(topics)
            statement += SQL(" topic = ANY(%s)")

        params.append(limit)
        statement += SQL(" ORDER BY notification_id LIMIT %s")

        connection = self.datastore.get_connection()
        with connection as conn, conn.cursor() as curs:
            curs.execute(statement, params, prepare=True)
            return [
                Notification(
                    id=row["notification_id"],
                    stream_id=row["stream_id"],
                    stream_position=row["stream_position"],
                    topic=row["topic"],
                    state=bytes(row["state"]),
                    event_id=row["event_id"] or NIL_UUID,
                    metadata=row["metadata"] or {},
                )
                for row in curs.fetchall()
            ]

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def max_notification_id(self) -> int | None:
        """Returns the maximum notification ID."""
        with self.datastore.get_connection() as conn, conn.cursor() as curs:
            curs.execute(self.max_notification_id_statement)
            fetchone = curs.fetchone()
            assert fetchone is not None
            return fetchone["max"]

    def _lock_table(self, curs: Cursor[DictRow]) -> None:
        # Acquire "EXCLUSIVE" table lock, to serialize transactions that insert
        # stored events, so that readers don't pass over gaps that are filled in
        # later. We want each transaction that will be issued with notification
        # IDs by the notification ID sequence to receive all its notification IDs
        # and then commit, before another transaction is issued with any notification
        # IDs. In other words, we want the insert order to be the same as the commit
        # order. We can accomplish this by locking the table for writes. The
        # EXCLUSIVE lock mode does not block SELECT statements, which acquire an
        # ACCESS SHARE lock, so the stored events table can be read concurrently
        # with writes and other reads. However, INSERT statements normally just
        # acquires ROW EXCLUSIVE locks, which risks the interleaving (within the
        # recorded sequence of notification IDs) of stored events from one transaction
        # with those of another transaction. And since one transaction will always
        # commit before another, the possibility arises when using ROW EXCLUSIVE locks
        # for readers that are tailing a notification log to miss items inserted later
        # but issued with lower notification IDs.
        # https://www.postgresql.org/docs/current/explicit-locking.html#LOCKING-TABLES
        # https://www.postgresql.org/docs/9.1/sql-lock.html
        # https://stackoverflow.com/questions/45866187/guarantee-monotonicity-of
        # -postgresql-serial-column-values-by-commit-order
        for lock_statement in self.lock_table_statements:
            curs.execute(lock_statement, prepare=True)

    def _notify_channel(self, curs: Cursor[DictRow]) -> None:
        curs.execute(SQL("NOTIFY {0}").format(Identifier(self.channel_name)))

    def _fetch_ids_after_insert_events(
        self,
        curs: Cursor[DictRow],
        stored_events: Sequence[StreamEvent],
        **_: Any,
    ) -> Sequence[int] | None:
        notification_ids: list[int] = []
        assert curs.statusmessage and curs.statusmessage.startswith(
            "INSERT"
        ), curs.statusmessage
        try:
            notification_ids = [row["notification_id"] for row in curs.fetchall()]
        except psycopg.ProgrammingError as e:
            msg = "Couldn't get all notification IDs "
            msg += f"(got {len(notification_ids)}, expected {len(stored_events)})"
            raise ProgrammingError(msg) from e
        return notification_ids

    @override
    def subscribe(
        self, after: int | None = None, topics: Sequence[str] = ()
    ) -> PostgresApplicationSubscription:
        return PostgresApplicationSubscription(recorder=self, gt=after, topics=topics)


class PostgresApplicationSubscription(
    ListenNotifyApplicationRecorderSubscription[PostgresApplicationRecorder]
):
    """
    PostgreSQL ``LISTEN``/``NOTIFY`` subscription for a `PostgresApplicationRecorder`.
    """

    def __init__(
        self,
        recorder: PostgresApplicationRecorder,
        gt: int | None = None,
        topics: Sequence[str] = (),
    ) -> None:
        assert isinstance(recorder, PostgresApplicationRecorder)
        self._is_listening = Event()
        self._listen_thread = Thread(target=self._listen_to_db)
        super().__init__(recorder=recorder, gt=gt, topics=topics)

    @override
    def __exit__(self, *args: object, **kwargs: Any) -> None:
        try:
            super().__exit__(*args, **kwargs)
        finally:
            self._listen_thread.join()

    @override
    def _listen(self) -> None:
        self._listen_thread.start()
        self._is_listening.wait()
        try:
            self._maybe_raise_thread_error()
        except BaseException:
            self._listen_thread.join()
            raise

    def _listen_to_db(self) -> None:
        try:
            with self._recorder.datastore.get_connection() as conn:
                conn.execute(
                    SQL("LISTEN {0}").format(Identifier(self._recorder.channel_name))
                )
                self._is_listening.set()
                try:
                    while not self._has_been_stopped and not self._thread_error:
                        # Wait for at most 0.1s so that the loop condition is
                        # checked regularly, and the thread can stop even when
                        # no notify messages are received. We aren't interested
                        # in the actual notify messages, just that one arrived.
                        for _ in conn.notifies(timeout=0.1, stop_after=1):
                            self._has_been_notified.set()
                finally:
                    if not conn.closed:
                        with contextlib.suppress(Exception):
                            conn.execute(
                                SQL("UNLISTEN {0}").format(
                                    Identifier(self._recorder.channel_name)
                                )
                            )

        except BaseException as e:
            self._maybe_set_thread_error(e)
            self.stop()
        finally:
            self._is_listening.set()


class PostgresProcessRecorder(
    PostgresTrackingRecorder, PostgresApplicationRecorder, AbstractProcessRecorder
):
    """
    PostgreSQL recorder combining application events and notification tracking.
    """

    def __init__(
        self,
        datastore: PostgresDatastore,
        *,
        events_table_name: str = "stored_events",
        tracking_table_name: str = "notification_tracking",
    ):
        super().__init__(
            datastore,
            tracking_table_name=tracking_table_name,
            events_table_name=events_table_name,
        )

    @override
    def _insert_events(
        self,
        curs: Cursor[DictRow],
        stored_events: Sequence[StreamEvent],
        **kwargs: Any,
    ) -> None:
        tracking: TrackingInfo | None = kwargs.get("tracking")
        if tracking is not None:
            self._insert_tracking_info(curs, tracking=tracking)
        super()._insert_events(curs, stored_events, **kwargs)

    @override
    def _insert_events_with_db_function(
        self, stored_events: Sequence[StreamEvent], **kwargs: Any
    ) -> int | None:
        tracking: TrackingInfo | None = kwargs.get("tracking")
        if tracking is None:
            return super()._insert_events_with_db_function(stored_events, **kwargs)

        pg_stored_events = [
            self.construct_pg_stored_event(
                stream_id=e.stream_id,
                stream_position=e.stream_position,
                topic=e.topic,
                state=e.state,
                event_id=e.event_id,
                metadata=e.metadata,
            )
            for e in stored_events
        ]
        with self.datastore.transaction(commit=True) as curs:
            self._insert_tracking_info(curs, tracking=tracking)
            if not pg_stored_events:
                return None
            return self._execute_db_function_insert_events(curs, pg_stored_events)


class PostgresStreamsFactory(
    BasePostgresFactory, StreamsInfrastructureFactory[PostgresTrackingRecorder]
):
    """
    Infrastructure factory constructing PostgreSQL stream-based recorders.
    """

    aggregate_recorder_class = PostgresAggregateRecorder
    application_recorder_class = PostgresApplicationRecorder
    tracking_recorder_class = PostgresTrackingRecorder
    process_recorder_class = PostgresProcessRecorder

    @override
    def aggregate_recorder(self, purpose: str = "events") -> PostgresAggregateRecorder:
        prefix = self.env.name.lower() or "stored"
        events_table_name = prefix + "_" + purpose
        recorder = type(self).aggregate_recorder_class(
            datastore=self.datastore,
            events_table_name=events_table_name,
        )
        if self.env_create_table():
            recorder.create_table()
        return recorder

    @override
    def application_recorder(self) -> PostgresApplicationRecorder:
        prefix = self.env.name.lower() or "stored"
        events_table_name = prefix + "_events"
        application_recorder_topic = self.env.get(self.APPLICATION_RECORDER_TOPIC)
        if application_recorder_topic:
            application_recorder_class: type[PostgresApplicationRecorder] = (
                resolve_topic(application_recorder_topic)
            )
            assert issubclass(application_recorder_class, PostgresApplicationRecorder)
        else:
            application_recorder_class = type(self).application_recorder_class

        recorder = application_recorder_class(
            datastore=self.datastore,
            events_table_name=events_table_name,
        )
        if self.env_create_table():
            recorder.create_table()
        return recorder

    @override
    def tracking_recorder(
        self, tracking_recorder_class: type[PostgresTrackingRecorder] | None = None
    ) -> PostgresTrackingRecorder:
        prefix = self.env.name.lower() or "notification"
        tracking_table_name = prefix + "_tracking"
        if tracking_recorder_class is None:
            tracking_recorder_topic = self.env.get(self.TRACKING_RECORDER_TOPIC)
            if tracking_recorder_topic:
                tracking_recorder_class = resolve_topic(tracking_recorder_topic)
            else:
                tracking_recorder_class = type(self).tracking_recorder_class
        assert tracking_recorder_class is not None
        assert issubclass(tracking_recorder_class, PostgresTrackingRecorder)
        recorder = tracking_recorder_class(
            datastore=self.datastore,
            tracking_table_name=tracking_table_name,
        )
        if self.env_create_table():
            recorder.create_table()
        return recorder

    @override
    def process_recorder(self) -> PostgresProcessRecorder:
        prefix = self.env.name.lower() or "stored"
        events_table_name = prefix + "_events"
        prefix = self.env.name.lower() or "notification"
        tracking_table_name = prefix + "_tracking"
        process_recorder_topic = self.env.get(self.PROCESS_RECORDER_TOPIC)
        if process_recorder_topic:
            process_recorder_class: type[PostgresProcessRecorder] = resolve_topic(
                process_recorder_topic
            )
            assert issubclass(process_recorder_class, PostgresProcessRecorder)
        else:
            process_recorder_class = type(self).process_recorder_class

        recorder = process_recorder_class(
            datastore=self.datastore,
            events_table_name=events_table_name,
            tracking_table_name=tracking_table_name,
        )
        if self.env_create_table():
            recorder.create_table()
        return recorder


Factory = PostgresStreamsFactory
