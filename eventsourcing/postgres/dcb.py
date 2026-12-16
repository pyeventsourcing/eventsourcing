from __future__ import annotations

import contextlib
import hashlib
import threading
from typing import TYPE_CHECKING, Any, NamedTuple, override

from psycopg.sql import SQL, Composed, Identifier
from psycopg.types.json import Jsonb

from eventsourcing.domain import NIL_UUID
from eventsourcing.errors import (
    IntegrityError,
    InterfaceError,
    InternalError,
    OperationalError,
    ProgrammingError,
)
from eventsourcing.persistence.dcb import (
    AbstractDcbRecorder,
    DcbAppendCondition,
    DcbEvent,
    DcbInfrastructureFactory,
    DcbListenNotifySubscription,
    DcbQuery,
    DcbQueryItem,
    DcbSequencedEvent,
    SimpleDcbReadResponse,
)
from eventsourcing.postgres.common import (
    BasePostgresFactory,
    PostgresDatastore,
    PostgresRecorder,
    PostgresTrackingRecorder,
)
from eventsourcing.utils import retry

if TYPE_CHECKING:
    from collections.abc import Sequence
    from uuid import UUID

    from psycopg import Cursor
    from psycopg.abc import Params
    from psycopg.rows import DictRow

    from eventsourcing.persistence.common import TrackingInfo

DB_TYPE_NAME_DCB_EVENT_TT = "dcb_event"

DB_TYPE_DCB_EVENT = SQL("""
CREATE TYPE {schema}.{event_type} AS (
    type text,
    data bytea,
    tags text[],
    event_id uuid,
    metadata jsonb
)
""")

DB_TYPE_NAME_DCB_QUERY_ITEM_TT = "dcb_query_item"

DB_TYPE_DCB_QUERY_ITEM = SQL("""
CREATE TYPE {schema}.{query_item_type} AS (
    types text[],
    tags text[]
)
""")

DB_TABLE_DCB_EVENTS = SQL("""
CREATE TABLE IF NOT EXISTS {schema}.{events_table} (
    id bigserial,
    type text NOT NULL,
    data bytea,
    tags text[] NOT NULL,
    event_id uuid,
    metadata jsonb
) WITH (
  autovacuum_enabled = true,
  autovacuum_vacuum_threshold = 100000000,  -- Effectively disables VACUUM
  autovacuum_vacuum_scale_factor = 0.5,     -- Same here, high scale factor
  autovacuum_analyze_threshold = 1000,      -- Triggers ANALYZE more often
  autovacuum_analyze_scale_factor = 0.01    -- Triggers after 1% new rows
)
""")

DB_INDEX_UNIQUE_ID_COVER_TYPE = SQL("""
CREATE UNIQUE INDEX IF NOT EXISTS {id_cover_type_index} ON
{schema}.{events_table} (id) INCLUDE (type)
""")

DB_INDEX_TYPE_ID = SQL("""
CREATE INDEX IF NOT EXISTS {type_id_index} ON
{schema}.{events_table} (type, id)
""")

DB_TABLE_DCB_TAGS = SQL("""
CREATE TABLE IF NOT EXISTS {schema}.{tags_table} (
    tag text NOT NULL,
    id bigint NOT NULL REFERENCES {schema}.{events_table} (id)
) WITH (
    autovacuum_enabled = true,
    autovacuum_vacuum_threshold = 100000000,  -- Effectively disables VACUUM
    autovacuum_vacuum_scale_factor = 0.5,     -- Same here, high scale factor
    autovacuum_analyze_threshold = 1000,      -- Triggers ANALYZE more often
    autovacuum_analyze_scale_factor = 0.01    -- Triggers after 1% new rows
)
""")

DB_INDEX_TAG_EVENT_ID = SQL("""
CREATE INDEX IF NOT EXISTS {tag_id_index} ON
{schema}.{tags_table} (tag, id)
""")

SQL_SELECT_MAX_ID = SQL("""
SELECT MAX(id) FROM {schema}.{events_table}
""")

# 1. Select all events (used for empty query or query containing a wildcard item).
SQL_SELECT_ALL = SQL("""
SELECT * FROM {schema}.{events_table}
WHERE id {op} COALESCE(%(after)s, {default_after})
ORDER BY id {direction}
LIMIT COALESCE(%(limit)s, 9223372036854775807)
""")

# 2. Fast path for untagged type-only queries (1 or more types across 1 or more items).
# Uses LATERAL per distinct type so PostgreSQL
# performs bounded index scans on (type, id).
SQL_SELECT_BY_TYPES = SQL("""
WITH candidate_ids AS (
    SELECT m.id
    FROM unnest(%(event_types)s::text[]) AS ut(allowed_type)
    JOIN LATERAL (
        SELECT e.id
        FROM {schema}.{events_table} e
        WHERE e.type = ut.allowed_type
          AND e.id {op} COALESCE(%(after)s, {default_after})
        ORDER BY e.id {direction}
        LIMIT COALESCE(%(limit)s, 9223372036854775807)
    ) m ON true
),
limited_ids AS (
    SELECT id
    FROM candidate_ids
    ORDER BY id {direction}
    LIMIT COALESCE(%(limit)s, 9223372036854775807)
)
SELECT e.*
FROM {schema}.{events_table} e
JOIN limited_ids l ON l.id = e.id
ORDER BY e.id {direction}
""")

# 3. Fast path for 1 query item with 1 tag (and 0..N types).
# Walks (tag, id) directly in ASC or DESC order without GROUP BY materialization.
SQL_SELECT_SINGLE_TAG = SQL("""
WITH filtered_ids AS (
    SELECT t.id AS id
    FROM {schema}.{tags_table} t
    JOIN {schema}.{events_table} m ON m.id = t.id
    WHERE t.tag = %(tag)s
      AND t.id {op} COALESCE(%(after)s, {default_after})
      AND (
          cardinality(%(allowed_types)s::text[]) = 0
          OR m.type = ANY(%(allowed_types)s::text[])
      )
    ORDER BY t.id {direction}
    LIMIT COALESCE(%(limit)s, 9223372036854775807)
)
SELECT e.*
FROM {schema}.{events_table} e
JOIN filtered_ids f ON f.id = e.id
ORDER BY e.id {direction}
""")

# 4. General DCB query supporting mixed tagged items,
# multi-tag items, and untagged type items.
SQL_SELECT_DCB_GENERAL = SQL("""
WITH raw_items AS (
    SELECT ordinality, types, tags
    FROM unnest(
        %(query_items)s::{schema}.{query_item_type}[]
    ) WITH ORDINALITY
),
tagged_matches AS (
    SELECT
        t.id AS id,
        ri.types AS allowed_types
    FROM raw_items ri
    JOIN {schema}.{tags_table} t
      ON t.tag = ANY(ri.tags)
    WHERE cardinality(ri.tags) > 0
      AND t.id {op} COALESCE(%(after)s, {default_after})
    GROUP BY t.id, ri.ordinality, ri.tags, ri.types
    HAVING COUNT(DISTINCT t.tag) = cardinality(ri.tags)
),
qualified_tagged_ids AS (
    SELECT tm.id
    FROM tagged_matches tm
    JOIN {schema}.{events_table} m ON m.id = tm.id
    WHERE
        m.id {op} COALESCE(%(after)s, {default_after})
        AND (
            cardinality(tm.allowed_types) IS NULL
            OR cardinality(tm.allowed_types) = 0
            OR m.type = ANY(tm.allowed_types)
        )
),
untagged_types AS (
    SELECT DISTINCT unnest(types) AS allowed_type
    FROM raw_items
    WHERE (cardinality(tags) IS NULL OR cardinality(tags) = 0)
      AND cardinality(types) > 0
),
qualified_untagged_ids AS (
    SELECT m.id
    FROM untagged_types ut
    JOIN LATERAL (
        SELECT e.id
        FROM {schema}.{events_table} e
        WHERE e.type = ut.allowed_type
          AND e.id {op} COALESCE(%(after)s, {default_after})
        ORDER BY e.id {direction}
        LIMIT COALESCE(%(limit)s, 9223372036854775807)
    ) m ON true
),
candidate_ids AS (
    SELECT id FROM qualified_tagged_ids
    UNION
    SELECT id FROM qualified_untagged_ids
),
limited_ids AS (
    SELECT id
    FROM candidate_ids
    ORDER BY id {direction}
    LIMIT COALESCE(%(limit)s, 9223372036854775807)
)
SELECT e.*
FROM {schema}.{events_table} e
JOIN limited_ids l ON l.id = e.id
ORDER BY e.id {direction}
""")


SQL_UNCONDITIONAL_APPEND = SQL("""
SELECT * FROM {schema}.{unconditional_append}(%(events)s) as max_id
""")

DB_FUNCTION_UNCONDITIONAL_APPEND = SQL("""
CREATE OR REPLACE FUNCTION {schema}.{unconditional_append}(
    new_events {schema}.{event_type}[]
) RETURNS SETOF bigint
LANGUAGE plpgsql AS $$
BEGIN
    IF COALESCE(cardinality(new_events), 0) = 0 THEN
        RETURN QUERY SELECT 0::bigint;
        RETURN;
    END IF;

    -- Serialize writers so sequence allocation matches commit order
    SET LOCAL lock_timeout = '{lock_timeout}s';
    LOCK TABLE {schema}.{events_table} IN EXCLUSIVE MODE;

    RETURN QUERY
    WITH new_data AS (
        SELECT * FROM unnest(new_events)
    ),
    inserted AS (
        INSERT INTO {schema}.{events_table} (type, data, tags, event_id, metadata)
        SELECT type, data, tags, event_id, metadata
        FROM new_data
        RETURNING id, tags
    ),
    expanded_tags AS (
        SELECT DISTINCT ins.id AS id, tag
        FROM inserted ins,
             unnest(ins.tags) AS tag
    ),
    tag_insert AS (
        INSERT INTO {schema}.{tags_table} (tag, id)
        SELECT tag, id
        FROM expanded_tags
    )
    SELECT MAX(id) FROM inserted;
    NOTIFY {channel};
END
$$;
""")

SQL_CONDITIONAL_APPEND = SQL("""
SELECT * FROM {schema}.{conditional_append}(
    %(query_items)s, %(after)s, %(events)s
) as max_id
""")

DB_FUNCTION_CONDITIONAL_APPEND = SQL("""
CREATE OR REPLACE FUNCTION {schema}.{conditional_append}(
    query_items {schema}.{query_item_type}[],
    after_id bigint,
    new_events {schema}.{event_type}[]
) RETURNS SETOF bigint
LANGUAGE plpgsql AS $$
DECLARE
    conflict_exists boolean := false;
BEGIN
    -- Step 0: Lock table in exclusive mode (reads can still read)
    SET LOCAL lock_timeout = '{lock_timeout}s';
    LOCK TABLE {schema}.{events_table} IN EXCLUSIVE MODE;

    -- Step 1: Check for conflicts across all DCB query shapes
    IF COALESCE(cardinality(query_items), 0) = 0
       OR EXISTS (
           SELECT 1
           FROM unnest(query_items) qi
           WHERE COALESCE(cardinality(qi.tags), 0) = 0
             AND COALESCE(cardinality(qi.types), 0) = 0
       )
    THEN
        -- Empty DcbQuery() or wildcard DcbQueryItem() matches ANY event after after_id.
        SELECT EXISTS (
            SELECT 1
            FROM {schema}.{events_table} e
            WHERE e.id > COALESCE(after_id, 0)
            LIMIT 1
        )
        INTO conflict_exists;

    ELSE
        -- Check both tagged items and untagged type-only items.
        WITH raw_items AS (
            SELECT ordinality, types, tags
            FROM unnest(query_items) WITH ORDINALITY
        ),
        tagged_matches AS (
            SELECT
                t.id AS id,
                ri.types AS allowed_types
            FROM raw_items ri
            JOIN {schema}.{tags_table} t
              ON t.tag = ANY(ri.tags)
            WHERE cardinality(ri.tags) > 0
              AND t.id > COALESCE(after_id, 0)
            GROUP BY t.id, ri.ordinality, ri.tags, ri.types
            HAVING COUNT(DISTINCT t.tag) = cardinality(ri.tags)
        ),
        qualified_tagged_ids AS (
            SELECT m.id
            FROM tagged_matches tm
            JOIN {schema}.{events_table} m ON m.id = tm.id
            WHERE
                m.id > COALESCE(after_id, 0)
                AND (
                    cardinality(tm.allowed_types) IS NULL
                    OR cardinality(tm.allowed_types) = 0
                    OR m.type = ANY(tm.allowed_types)
                )
            LIMIT 1
        ),
        untagged_types AS (
            SELECT DISTINCT unnest(types) AS allowed_type
            FROM raw_items
            WHERE (cardinality(tags) IS NULL OR cardinality(tags) = 0)
              AND cardinality(types) > 0
        ),
        qualified_untagged_ids AS (
            SELECT m.id
            FROM untagged_types ut
            JOIN LATERAL (
                SELECT e.id
                FROM {schema}.{events_table} e
                WHERE e.type = ut.allowed_type
                  AND e.id > COALESCE(after_id, 0)
                ORDER BY e.id ASC
                LIMIT 1
            ) m ON true
            LIMIT 1
        )
        SELECT EXISTS (
            SELECT 1 FROM qualified_tagged_ids
            UNION ALL
            SELECT 1 FROM qualified_untagged_ids
        )
        INTO conflict_exists;
    END IF;

    -- Step 2: Insert if no conflicts
    IF NOT conflict_exists THEN
        IF COALESCE(cardinality(new_events), 0) = 0 THEN
            RETURN QUERY SELECT 0::bigint;
        ELSE
            RETURN QUERY
            WITH new_data AS (
                SELECT * FROM unnest(new_events)
            ),
            inserted AS (
                INSERT INTO {schema}.{events_table}
                (type, data, tags, event_id, metadata)
                SELECT type, data, tags, event_id, metadata
                FROM new_data
                RETURNING id, tags
            ),
            expanded_tags AS (
                SELECT DISTINCT ins.id AS id, tag
                FROM inserted ins,
                     unnest(ins.tags) AS tag
            ),
            tag_insert AS (
                INSERT INTO {schema}.{tags_table} (tag, id)
                SELECT tag, id
                FROM expanded_tags
            )
            SELECT MAX(id) FROM inserted;
            NOTIFY {channel};
        END IF;
    END IF;

    -- If conflict exists, return empty result
    RETURN;
END
$$;
""")

SQL_EXPLAIN = SQL("EXPLAIN")
SQL_EXPLAIN_ANALYZE = SQL("EXPLAIN (ANALYZE, BUFFERS, VERBOSE)")

_FORWARD_SQL_KWARGS = {
    "op": SQL(">"),
    "default_after": SQL("0"),
    "direction": SQL("ASC"),
}

_BACKWARD_SQL_KWARGS = {
    "op": SQL("<"),
    "default_after": SQL("9223372036854775807"),
    "direction": SQL("DESC"),
}


def _derive_identifier(base: str, suffix: str) -> str:
    name = f"{base}{suffix}"
    if len(name) <= PostgresRecorder.MAX_IDENTIFIER_LEN:
        return name
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:8]  # pragma: no cover
    prefix_len = (  # pragma: no cover
        PostgresRecorder.MAX_IDENTIFIER_LEN - len(suffix) - len(digest) - 1
    )
    return f"{base[:prefix_len]}_{digest}{suffix}"  # pragma: no cover


class PostgresDcbRecorder(AbstractDcbRecorder, PostgresTrackingRecorder):
    """
    PostgreSQL DCB recorder using a tag-table schema, PL/pgSQL functions
    for atomic conditional appends, and LISTEN/NOTIFY for subscriptions.
    """

    def __init__(
        self,
        datastore: PostgresDatastore,
        *,
        events_table_name: str = "dcb_events",
        tracking_table_name: str | None = None,
    ):
        self.check_identifier_length(events_table_name)
        resolved_tracking_table = (
            tracking_table_name
            if tracking_table_name is not None
            else _derive_identifier(events_table_name, "_tracking")
        )
        super().__init__(datastore, tracking_table_name=resolved_tracking_table)

        # Define identifiers.
        self.events_table_name = events_table_name
        self.channel_name = self.events_table_name.replace(".", "_")
        self.tags_table_name = _derive_identifier(self.events_table_name, "_tags")
        self.index_name_id_cover_type = _derive_identifier(
            self.events_table_name, "_idx_id_type"
        )
        self.index_name_type_id = _derive_identifier(
            self.events_table_name, "_idx_type_id"
        )
        self.index_name_tag_id = _derive_identifier(self.tags_table_name, "_idx_tag_id")
        self.unconditional_append_func_name = _derive_identifier(
            self.events_table_name, "_uappend"
        )
        self.conditional_append_func_name = _derive_identifier(
            self.events_table_name, "_cappend"
        )

        # Check identifier lengths.
        self.check_identifier_length(self.tags_table_name)
        self.check_identifier_length(self.index_name_id_cover_type)
        self.check_identifier_length(self.index_name_type_id)
        self.check_identifier_length(self.index_name_tag_id)
        self.check_identifier_length(self.unconditional_append_func_name)
        self.check_identifier_length(self.conditional_append_func_name)
        self.check_identifier_length(DB_TYPE_NAME_DCB_EVENT_TT)
        self.check_identifier_length(DB_TYPE_NAME_DCB_QUERY_ITEM_TT)

        # Register composite database types.
        self.datastore.db_type_names.add(DB_TYPE_NAME_DCB_EVENT_TT)
        self.datastore.db_type_names.add(DB_TYPE_NAME_DCB_QUERY_ITEM_TT)
        self.datastore.register_type_adapters()

        # Define SQL template keyword arguments.
        self.sql_kwargs = {
            "schema": Identifier(self.datastore.schema),
            "events_table": Identifier(self.events_table_name),
            "channel": Identifier(self.channel_name),
            "tags_table": Identifier(self.tags_table_name),
            "event_type": Identifier(DB_TYPE_NAME_DCB_EVENT_TT),
            "query_item_type": Identifier(DB_TYPE_NAME_DCB_QUERY_ITEM_TT),
            "id_cover_type_index": Identifier(self.index_name_id_cover_type),
            "type_id_index": Identifier(self.index_name_type_id),
            "tag_id_index": Identifier(self.index_name_tag_id),
            "unconditional_append": Identifier(self.unconditional_append_func_name),
            "conditional_append": Identifier(self.conditional_append_func_name),
            "lock_timeout": self.datastore.lock_timeout,
        }

        # Format and extend SQL create statements.
        self.sql_create_statements.extend([
            self._format(DB_TYPE_DCB_EVENT),
            self._format(DB_TYPE_DCB_QUERY_ITEM),
            self._format(DB_TABLE_DCB_EVENTS),
            self._format(DB_INDEX_UNIQUE_ID_COVER_TYPE),
            self._format(DB_INDEX_TYPE_ID),
            self._format(DB_TABLE_DCB_TAGS),
            self._format(DB_INDEX_TAG_EVENT_ID),
            self._format(DB_FUNCTION_UNCONDITIONAL_APPEND),
            self._format(DB_FUNCTION_CONDITIONAL_APPEND),
        ])

        # Format directional read SQL statements (separate plans for ASC / DESC).
        self.sql_select_all_asc = self._format_directional(
            SQL_SELECT_ALL, backwards=False
        )
        self.sql_select_all_desc = self._format_directional(
            SQL_SELECT_ALL, backwards=True
        )

        self.sql_select_by_types_asc = self._format_directional(
            SQL_SELECT_BY_TYPES, backwards=False
        )
        self.sql_select_by_types_desc = self._format_directional(
            SQL_SELECT_BY_TYPES, backwards=True
        )

        self.sql_select_single_tag_asc = self._format_directional(
            SQL_SELECT_SINGLE_TAG, backwards=False
        )
        self.sql_select_single_tag_desc = self._format_directional(
            SQL_SELECT_SINGLE_TAG, backwards=True
        )

        self.sql_select_dcb_general_asc = self._format_directional(
            SQL_SELECT_DCB_GENERAL, backwards=False
        )
        self.sql_select_dcb_general_desc = self._format_directional(
            SQL_SELECT_DCB_GENERAL, backwards=True
        )

        # Format other SQL statements.
        self.sql_select_max_id = self._format(SQL_SELECT_MAX_ID)
        self.sql_unconditional_append = self._format(SQL_UNCONDITIONAL_APPEND)
        self.sql_conditional_append = self._format(SQL_CONDITIONAL_APPEND)

    def _format(self, sql: SQL) -> Composed:
        return sql.format(**self.sql_kwargs)

    def _format_directional(self, sql: SQL, *, backwards: bool) -> Composed:
        direction_kwargs = _BACKWARD_SQL_KWARGS if backwards else _FORWARD_SQL_KWARGS
        return sql.format(**self.sql_kwargs, **direction_kwargs)

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def head(self) -> int | None:
        with self.datastore.cursor() as curs:
            self._execute(curs, self.sql_select_max_id, explain=False)
            row = curs.fetchone()
            return row["max"] if row is not None else None

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def read(
        self,
        query: DcbQuery | None = None,
        *,
        backwards: bool = False,
        after: int | None = None,
        limit: int | None = None,
    ) -> SimpleDcbReadResponse:
        with self.datastore.cursor() as curs:
            events, head = self._read(
                curs=curs,
                query=query,
                backwards=backwards,
                after=after,
                limit=limit,
                return_head=True,
            )
            # TODO: Actually return an iterator from _read()!
            return SimpleDcbReadResponse(events=iter(events), head=head)

    def _read(
        self,
        curs: Cursor[DictRow],
        query: DcbQuery | None = None,
        *,
        backwards: bool = False,
        after: int | None = None,
        limit: int | None = None,
        return_head: bool = True,
    ) -> tuple[Sequence[DcbSequencedEvent], int | None]:
        need_max_id = return_head and (
            limit is None and (backwards or after is None or after <= 0)
        )
        if need_max_id:
            self._execute(curs, self.sql_select_max_id, explain=False)
            row = curs.fetchone()
            last_committed_position: int | None = None if row is None else row["max"]
        else:
            last_committed_position = None

        if limit == 0:
            rows: list[DictRow] = []

        elif not query or not query.items or self._has_wildcard_query_item(query):
            # Path 1: Select all (empty query or contains
            # a wildcard QueryItem(types=[], tags=[])).
            statement = (
                self.sql_select_all_desc if backwards else self.sql_select_all_asc
            )
            self._execute(
                curs,
                statement,
                {
                    "after": after,
                    "limit": limit,
                },
                explain=False,
            )
            rows = curs.fetchall()

        elif self._all_query_items_have_no_tags(query):
            # Path 2: Untagged type-only query (1..N items,
            # each having >= 1 type and 0 tags).
            distinct_types = list(
                dict.fromkeys(t for item in query.items for t in item.types)
            )
            statement = (
                self.sql_select_by_types_desc
                if backwards
                else self.sql_select_by_types_asc
            )
            self._execute(
                curs,
                statement,
                {
                    "event_types": distinct_types,
                    "after": after,
                    "limit": limit,
                },
                explain=False,
            )
            rows = curs.fetchall()

        elif self._is_single_tag_query(query):
            # Path 3: Single query item with exactly 1 unique tag (and 0..N types).
            item = query.items[0]
            unique_tag = item.tags[0]
            distinct_types = list(dict.fromkeys(item.types))
            statement = (
                self.sql_select_single_tag_desc
                if backwards
                else self.sql_select_single_tag_asc
            )
            self._execute(
                curs,
                statement,
                {
                    "tag": unique_tag,
                    "allowed_types": distinct_types,
                    "after": after,
                    "limit": limit,
                },
                explain=False,
            )
            rows = curs.fetchall()

        else:
            # Path 4: General DCB query (multi-tag, multi-item,
            # or mixed tagged + untagged items).
            psycopg_dcb_query_items = self._construct_psycopg_query_items(query.items)
            statement = (
                self.sql_select_dcb_general_desc
                if backwards
                else self.sql_select_dcb_general_asc
            )
            self._execute(
                curs,
                statement,
                {
                    "query_items": psycopg_dcb_query_items,
                    "after": after,
                    "limit": limit,
                },
                explain=False,
            )
            rows = curs.fetchall()

        events = [
            DcbSequencedEvent(
                event=DcbEvent(
                    type=row["type"],
                    data=bytes(row["data"]),
                    tags=row["tags"],
                    event_id=row["event_id"] or NIL_UUID,
                    metadata=row["metadata"] or {},
                ),
                position=row["id"],
            )
            for row in rows
        ]

        if not return_head:
            return events, None

        # Update last_committed_position if a concurrent transaction inserted events
        # between SELECT MAX(id) and the read query.
        if need_max_id and events:
            highest_seen = events[0].position if backwards else events[-1].position
            last_committed_position = max(last_committed_position or 0, highest_seen)

        head = self._calc_read_response_head(
            after=after,
            backwards=backwards,
            limit=limit,
            last_committed_position=last_committed_position,
            last_event_position=events[-1].position if events else None,
        )
        return events, head

    @staticmethod
    def _calc_read_response_head(
        *,
        after: int | None,
        backwards: bool,
        limit: int | None,
        last_committed_position: int | None,
        last_event_position: int | None,
    ) -> int | None:
        # Exact mirror of UmaDB's calc_read_response_head using exclusive `after`:
        #   forward:  start = None if after is None else after + 1
        #   backward: start = None if after is None else after - 1
        if not backwards:
            if after is not None and after >= 1:
                # Forward: missed the beginning (start >= 2 <=> after >= 1)
                return None
            if limit is not None:
                # Forward with limit from the beginning: safe up to the last event read
                return last_event_position
            # Forward from the beginning (after is None or after <= 0) with no limit
            return last_committed_position

        if limit is not None:
            # Backward with a limit: doesn't reach the start, no safe cursor
            return None

        if after is None or last_committed_position is None:
            # Backward with no limit:
            # - after is None -> last_committed_position
            # - last_committed_position is None (empty store) -> None
            return last_committed_position

        # Here mypy knows both `after` and `last_committed_position` are `int`
        start = max(0, after - 1)
        return min(start, last_committed_position)

    @override
    def subscribe(
        self,
        query: DcbQuery | None = None,
        *,
        after: int | None = None,
    ) -> PostgresDcbSubscription:
        return PostgresDcbSubscription(
            recorder=self,
            query=query,
            after=after,
        )

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def append(
        self,
        events: Sequence[DcbEvent],
        condition: DcbAppendCondition | None = None,
        tracking: TrackingInfo | None = None,
    ) -> int:
        if condition is None and tracking is None and not events:
            return 0

        psycopg_dcb_events = self._construct_psycopg_dcb_events(events)

        # Single-statement appends do not need an explicit outer transaction block
        # unless paired with tracking insertion.
        needs_transaction = tracking is not None
        with (
            self.datastore.transaction(commit=True)
            if needs_transaction
            else self.datastore.cursor()
        ) as curs:
            if tracking is not None:
                self._insert_tracking_info(curs, tracking)
            if condition is not None:
                psycopg_dcb_query_items = self._construct_psycopg_query_items(
                    condition.fail_if_events_match.items
                )
                self._execute(
                    curs,
                    self.sql_conditional_append,
                    {
                        "query_items": psycopg_dcb_query_items,
                        "after": condition.after,
                        "events": psycopg_dcb_events,
                    },
                    explain=False,
                )
                row = curs.fetchone()
                if row is None:
                    raise IntegrityError(condition)

                return row["max_id"]

            if events:
                return self._unconditional_append(curs, psycopg_dcb_events)

            return 0

    def _unconditional_append(
        self, curs: Cursor[DictRow], psycopg_dcb_events: list[PsycopgDcbEvent]
    ) -> int:
        self._execute(
            curs,
            self.sql_unconditional_append,
            {
                "events": psycopg_dcb_events,
            },
            explain=False,
        )
        row = curs.fetchone()
        if row is None:  # pragma: no cover
            msg = "Shouldn't get here"
            raise InternalError(msg)

        return row["max_id"]

    def _get_composite_python_type(self, type_name: str) -> Any:
        try:
            return self.datastore.psycopg_python_types[type_name]
        except KeyError:  # pragma: no cover
            self.datastore.register_type_adapters()
        try:  # pragma: no cover
            return self.datastore.psycopg_python_types[type_name]
        except KeyError:  # pragma: no cover
            msg = f"Composite type '{type_name}' not found"
            raise ProgrammingError(msg) from None

    def _construct_psycopg_dcb_events(
        self, dcb_events: Sequence[DcbEvent]
    ) -> list[PsycopgDcbEvent]:
        if not dcb_events:
            return []
        event_cls = self._get_composite_python_type(DB_TYPE_NAME_DCB_EVENT_TT)
        return [
            event_cls(
                type=e.type,
                data=e.data,
                tags=list(e.tags),
                event_id=e.event_id,
                metadata=Jsonb(e.metadata),
            )
            for e in dcb_events
        ]

    def _construct_psycopg_query_items(
        self, query_items: Sequence[DcbQueryItem]
    ) -> list[PsycopgDcbQueryItem]:
        if not query_items:
            return []
        query_item_cls = self._get_composite_python_type(DB_TYPE_NAME_DCB_QUERY_ITEM_TT)
        return [
            query_item_cls(
                types=list(dict.fromkeys(q.types)),
                # Deduplicate tags so cardinality matches COUNT(DISTINCT t.tag).
                tags=list(dict.fromkeys(q.tags)),
            ) for q in query_items
        ]

    def _has_wildcard_query_item(self, query: DcbQuery) -> bool:
        return any(len(q.tags) == 0 and len(q.types) == 0 for q in query.items)

    def _all_query_items_have_no_tags(self, query: DcbQuery) -> bool:
        return len(query.items) > 0 and all(len(q.tags) == 0 for q in query.items)

    def _is_single_tag_query(self, query: DcbQuery) -> bool:
        return len(query.items) == 1 and len(set(query.items[0].tags)) == 1

    def _execute(
        self,
        cursor: Cursor[DictRow],
        statement: Composed,
        params: Params | None = None,
        *,
        explain: bool = False,
        prepare: bool = True,
    ) -> None:
        if explain:  # pragma: no cover
            print()  # noqa: T201
            print("Statement:", statement.as_string().strip())  # noqa: T201
            print("Params:", params)  # noqa: T201
            print()  # noqa: T201
            cursor.execute(SQL_EXPLAIN + statement, params)
            rows = cursor.fetchall()
            print("\n".join([r["QUERY PLAN"] for r in rows]))  # noqa: T201
            print()  # noqa: T201
        cursor.execute(statement, params, prepare=prepare)


class PsycopgDcbEvent(NamedTuple):
    type: str
    data: bytes
    tags: list[str]
    event_id: UUID
    metadata: dict[str, str]


class PsycopgDcbQueryItem(NamedTuple):
    types: list[str]
    tags: list[str]


class PostgresDcbSubscription(DcbListenNotifySubscription[PostgresDcbRecorder]):
    """PostgreSQL ``LISTEN``/``NOTIFY`` subscription for a `PostgresDcbRecorder`."""

    def __init__(
        self,
        recorder: PostgresDcbRecorder,
        query: DcbQuery | None = None,
        after: int | None = None,
    ) -> None:
        assert isinstance(recorder, PostgresDcbRecorder)
        self._is_listening = threading.Event()
        self._listen_thread = threading.Thread(target=self._listen_to_db)
        super().__init__(recorder=recorder, query=query, after=after)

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
        except BaseException:  # pragma: no cover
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
        except BaseException as e:  # pragma: no cover
            self._maybe_set_thread_error(e)
            self.stop()
        finally:
            self._is_listening.set()


class PostgresFactoryDcb(
    BasePostgresFactory,
    DcbInfrastructureFactory,
):
    """
    Infrastructure factory constructing PostgreSQL DCB recorders.
    """

    @override
    def dcb_recorder(self) -> PostgresDcbRecorder:
        prefix = self.env.name.lower() or "dcb"
        recorder = PostgresDcbRecorder(
            datastore=self.datastore,
            events_table_name=f"{prefix}_events",
            tracking_table_name=f"{prefix}_tracking",
        )
        if self.env_create_table():
            recorder.create_table()
        return recorder


del BasePostgresFactory
del DcbInfrastructureFactory
