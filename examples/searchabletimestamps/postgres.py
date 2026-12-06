from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any, cast, override

from psycopg.sql import SQL, Identifier

from eventsourcing.postgres import PostgresProcessRecorder
from eventsourcing.postgres.streams import PostgresFactoryStreams
from examples.searchabletimestamps.persistence import SearchableTimestampsRecorder

if TYPE_CHECKING:
    from collections.abc import Sequence

    from psycopg import Cursor
    from psycopg.rows import DictRow

    from eventsourcing.persistence.streams import StoredEvent
    from eventsourcing.postgres import PostgresDatastore


class PostgresSearchableTimestampsRecorder(
    SearchableTimestampsRecorder, PostgresProcessRecorder
):
    def __init__(
        self,
        datastore: PostgresDatastore,
        events_table_name: str = "stored_events",
        event_timestamps_table_name: str = "event_timestamps",
    ):
        super().__init__(datastore, events_table_name=events_table_name)
        self.check_identifier_length(event_timestamps_table_name)
        self.event_timestamps_table_name = event_timestamps_table_name

        self.sql_create_statements.append(
            SQL(
                "CREATE TABLE IF NOT EXISTS {0}.{1} ("
                "stream_id uuid NOT NULL, "
                "stream_position bigint NOT NULL, "
                "timestamp timestamp with time zone, "
                "PRIMARY KEY "
                "(stream_id, timestamp))"
            ).format(
                Identifier(self.datastore.schema),
                Identifier(self.event_timestamps_table_name),
            )
        )

        self.insert_event_timestamp_statement = SQL(
            "INSERT INTO {0}.{1} VALUES (%s, %s, %s)"
        ).format(
            Identifier(self.datastore.schema),
            Identifier(self.event_timestamps_table_name),
        )

        self.select_event_timestamp_statement = SQL(
            "SELECT stream_position FROM {0}.{1} WHERE "
            "stream_id = %s AND "
            "timestamp <= %s "
            "ORDER BY stream_position DESC "
            "LIMIT 1"
        ).format(
            Identifier(self.datastore.schema),
            Identifier(self.event_timestamps_table_name),
        )

    @override
    def _insert_events(
        self,
        curs: Cursor[DictRow],
        stored_events: Sequence[StoredEvent],
        **kwargs: Any,
    ) -> None:
        # Insert event timestamps.
        event_timestamps_data = cast(
            list[tuple[str, int, datetime]],
            kwargs.get("event_timestamps_data"),
        )
        for stream_id, stream_position, timestamp in event_timestamps_data:
            curs.execute(
                query=self.insert_event_timestamp_statement,
                params=(stream_id, stream_position, timestamp),
                prepare=True,
            )
        super()._insert_events(curs, stored_events, **kwargs)

    @override
    def get_version_at_timestamp(
        self, stream_id: str, timestamp: datetime
    ) -> int | None:
        with self.datastore.get_connection() as conn, conn.cursor() as curs:
            curs.execute(
                query=self.select_event_timestamp_statement,
                params=(stream_id, timestamp),
                prepare=True,
            )
            for row in curs.fetchall():
                return row["stream_position"]
            return None


class SearchableTimestampsInfrastructureFactory(PostgresFactoryStreams):
    @override
    def process_recorder(self) -> PostgresSearchableTimestampsRecorder:
        prefix = self.env.name.lower() or "stored"
        events_table_name = prefix + "_events"
        event_timestamps_table_name = prefix + "_timestamps"
        recorder = PostgresSearchableTimestampsRecorder(
            datastore=self.datastore,
            events_table_name=events_table_name,
            event_timestamps_table_name=event_timestamps_table_name,
        )
        recorder.create_table()
        return recorder


del PostgresFactoryStreams
