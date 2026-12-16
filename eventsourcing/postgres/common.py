from __future__ import annotations

import contextlib
import logging
from asyncio import CancelledError
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any, Generic, cast, override

import psycopg
import psycopg_pool
from psycopg import Connection, Cursor, Error
from psycopg.errors import DuplicateObject
from psycopg.rows import DictRow, dict_row
from psycopg.sql import SQL, Composed, Identifier
from psycopg.types.composite import CompositeInfo, register_composite
from psycopg_pool.abc import (
    CT,
    ConnectFailedCB,
    ConnectionCB,
    ConninfoParam,
    KwargsParam,
)

from eventsourcing.common import ClosingContextManager
from eventsourcing.errors import (
    DatabaseError,
    DataError,
    IntegrityError,
    InterfaceError,
    InternalError,
    NotSupportedError,
    OperationalError,
    PersistenceError,
    ProgrammingError,
)
from eventsourcing.persistence.common import (
    AbstractTrackingRecorder,
    BaseInfrastructureFactory,
    TrackingInfo,
)
from eventsourcing.utils import resolve_topic, retry, strtobool

logging.getLogger("psycopg.pool").setLevel(logging.ERROR)
logging.getLogger("psycopg").setLevel(logging.ERROR)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from eventsourcing.common import Environment

# Copy of "private" psycopg.errors._NO_TRACEBACK (in case it changes)
# From psycopg: "Don't show a complete traceback upon raising these exception.
# Usually the traceback starts from internal functions (for instance in the
# server communication callbacks) but, for the end user, it's more important
# to get the high level information about where the exception was raised, for
# instance in a certain `Cursor.execute()`."
NO_TRACEBACK = (Error, KeyboardInterrupt, CancelledError)


class ConnectionPool(psycopg_pool.ConnectionPool[CT], Generic[CT]):  # noqa: UP046
    def __init__(  # noqa: PLR0913
        self,
        conninfo: ConninfoParam = "",
        *,
        connection_class: type[CT] = cast(type[CT], Connection),  # noqa: B008
        kwargs: KwargsParam | None = None,
        min_size: int = 4,
        max_size: int | None = None,
        open: bool | None = None,  # noqa: A002
        configure: ConnectionCB[CT] | None = None,
        check: ConnectionCB[CT] | None = None,
        reset: ConnectionCB[CT] | None = None,
        name: str | None = None,
        close_returns: bool = False,
        timeout: float = 30.0,
        max_waiting: int = 0,
        max_lifetime: float = 60 * 60.0,
        max_idle: float = 10 * 60.0,
        reconnect_timeout: float = 5 * 60.0,
        reconnect_failed: ConnectFailedCB | None = None,
        num_workers: int = 3,
        get_password_func: Callable[[], str] | None = None,
    ) -> None:
        self.get_password_func = get_password_func
        super().__init__(
            conninfo,
            connection_class=connection_class,
            kwargs=kwargs,
            min_size=min_size,
            max_size=max_size,
            open=open,
            configure=configure,
            check=check,
            reset=reset,
            name=name,
            close_returns=close_returns,
            timeout=timeout,
            max_waiting=max_waiting,
            max_lifetime=max_lifetime,
            max_idle=max_idle,
            reconnect_timeout=reconnect_timeout,
            reconnect_failed=reconnect_failed,
            num_workers=num_workers,
        )

    @override
    def _connect(self, timeout: float | None = None) -> CT:
        if self.get_password_func:
            assert isinstance(self.kwargs, dict)
            self.kwargs["password"] = self.get_password_func()
        return super()._connect(timeout=timeout)


class PostgresDatastore(ClosingContextManager):
    """
    Manages PostgreSQL connection pooling, transactions, and schema setup.
    """

    def __init__(  # noqa: PLR0913
        self,
        dbname: str,
        host: str,
        port: str | int,
        user: str,
        password: str,
        *,
        connect_timeout: float = 5.0,
        idle_in_transaction_session_timeout: float = 0,
        pool_size: int = 1,
        max_overflow: int = 0,
        max_waiting: int = 0,
        conn_max_age: float = 60 * 60.0,
        pre_ping: bool = False,
        lock_timeout: int = 0,
        schema: str = "",
        pool_open_timeout: float | None = None,
        get_password_func: Callable[[], str] | None = None,
        single_row_tracking: bool = True,
        enable_db_functions: bool = False,
    ):
        self.idle_in_transaction_session_timeout = idle_in_transaction_session_timeout
        self.pre_ping = pre_ping
        self.pool_open_timeout = pool_open_timeout
        self.single_row_tracking = single_row_tracking
        self.lock_timeout = lock_timeout
        self.schema = schema.strip() or "public"
        self.enable_db_functions = enable_db_functions

        check = ConnectionPool.check_connection if pre_ping else None
        self.db_type_names = set[str]()
        self.psycopg_type_adapters: dict[str, CompositeInfo] = {}
        self.psycopg_python_types: dict[str, Any] = {}
        self.pool = ConnectionPool(
            get_password_func=get_password_func,
            connection_class=Connection[DictRow],
            kwargs={
                "dbname": dbname,
                "host": host,
                "port": port,
                "user": user,
                "password": password,
                "row_factory": dict_row,
            },
            min_size=pool_size,
            max_size=pool_size + max_overflow,
            open=False,
            configure=self.after_connect_func(),
            timeout=connect_timeout,
            max_waiting=max_waiting,
            max_lifetime=conn_max_age,
            check=check,  # pyright: ignore [reportArgumentType]
        )

    def after_connect_func(self) -> Callable[[Connection[Any]], None]:
        set_idle_in_transaction_session_timeout_statement = SQL(
            "SET idle_in_transaction_session_timeout = '{0}ms'"
        ).format(int(self.idle_in_transaction_session_timeout * 1000))

        # Avoid passing a bound method to the pool,
        # to avoid creating a circular ref to self.
        def after_connect(conn: Connection[DictRow]) -> None:
            # Put connection in auto-commit mode.
            conn.autocommit = True

            # Set idle in transaction session timeout.
            conn.cursor().execute(set_idle_in_transaction_session_timeout_statement)

        return after_connect

    def register_type_adapters(self) -> None:
        # Construct and/or register composite type adapters.
        unregistered_names = [
            name
            for name in self.db_type_names
            if name not in self.psycopg_type_adapters
        ]
        if not unregistered_names:
            return
        with self.get_connection() as conn:
            for name in unregistered_names:
                # Construct type adapter from database info.
                info = CompositeInfo.fetch(conn, f"{self.schema}.{name}")
                if info is None:
                    continue
                # Register the type adapter centrally.
                register_composite(info, conn)
                # Cache the python type for our own use.
                self.psycopg_type_adapters[name] = info
                assert info.python_type is not None, info
                self.psycopg_python_types[name] = info.python_type

    @contextmanager
    def get_connection(self) -> Generator[Connection[DictRow]]:
        try:
            wait = self.pool_open_timeout is not None
            timeout = self.pool_open_timeout or 30.0
            self.pool.open(wait, timeout)

            with self.pool.connection() as conn:
                # Make sure the connection has the type adapters.
                for info in self.psycopg_type_adapters.values():
                    if not conn.adapters.types.get(info.oid):
                        register_composite(info, conn)
                # Yield connection.
                yield conn
        except psycopg.InterfaceError as e:
            # conn.close()
            raise InterfaceError(str(e)) from e
        except psycopg.OperationalError as e:
            # conn.close()
            raise OperationalError(str(e)) from e
        except psycopg.DataError as e:
            raise DataError(str(e)) from e
        except psycopg.IntegrityError as e:
            raise IntegrityError(str(e)) from e
        except psycopg.InternalError as e:
            raise InternalError(str(e)) from e
        except psycopg.ProgrammingError as e:
            raise ProgrammingError(str(e)) from e
        except psycopg.NotSupportedError as e:
            raise NotSupportedError(str(e)) from e
        except psycopg.DatabaseError as e:
            raise DatabaseError(str(e)) from e
        except psycopg.Error as e:
            # conn.close()
            raise PersistenceError(str(e)) from e
        except Exception:
            # conn.close()
            raise

    @contextmanager
    def cursor(self) -> Generator[Cursor[DictRow]]:
        with self.get_connection() as conn:
            yield conn.cursor()

    @contextmanager
    def transaction(self, *, commit: bool = False) -> Generator[Cursor[DictRow]]:
        with self.get_connection() as conn, conn.transaction(force_rollback=not commit):
            yield conn.cursor()

    def close(self) -> None:
        with contextlib.suppress(AttributeError):
            self.pool.close()


class PostgresRecorder:
    """
    Base PostgreSQL recorder wrapping a `PostgresDatastore`.
    """

    MAX_IDENTIFIER_LEN = 63
    # From the PostgreSQL docs: "The system uses no more than NAMEDATALEN-1 bytes
    # of an identifier; longer names can be written in commands, but they will be
    # truncated. By default, NAMEDATALEN is 64 so the maximum identifier length is
    # 63 bytes." https://www.postgresql.org/docs/current/sql-syntax-lexical.html

    def __init__(
        self,
        datastore: PostgresDatastore,
    ):
        self.datastore = datastore
        self.sql_create_statements: list[Composed] = []

    @staticmethod
    def check_identifier_length(table_name: str) -> None:
        if len(table_name) > PostgresRecorder.MAX_IDENTIFIER_LEN:
            msg = f"Identifier too long: {table_name}"
            raise ProgrammingError(msg)

    def create_table(self) -> None:
        # Create composite types.
        for statement in self.sql_create_statements:
            if "CREATE TYPE" in statement.as_string():
                # Do in own transaction, because there is no 'IF NOT EXISTS' option
                # when creating types, and if exists, then a DuplicateObject error
                # is raised, terminating the transaction and causing an opaque error.
                with (
                    self.datastore.transaction(commit=True) as curs,
                    contextlib.suppress(DuplicateObject),
                ):
                    curs.execute(statement, prepare=False)
                    # try:
                    # except psycopg.errors.SyntaxError as e:
                    #     msg = f"Syntax error: '{e}' in: {statement.as_string()}"
                    #     raise ProgrammingError(msg) from e

        # Create tables, indexes, types, functions, and procedures.
        with self.datastore.transaction(commit=True) as curs:
            self._create_table(curs)

        # Register type adapters.
        self.datastore.register_type_adapters()

    def _create_table(self, curs: Cursor[DictRow]) -> None:
        for statement in self.sql_create_statements:
            if "CREATE TYPE" not in statement.as_string():
                try:
                    curs.execute(statement, prepare=False)
                except psycopg.errors.SyntaxError as e:
                    msg = f"Syntax error: '{e}' in: {statement.as_string()}"
                    raise ProgrammingError(msg) from e


class PostgresTrackingRecorder(PostgresRecorder, AbstractTrackingRecorder):
    """
    PostgreSQL tracking recorder storing processed notification positions.
    """

    def __init__(
        self,
        datastore: PostgresDatastore,
        *,
        tracking_table_name: str = "notification_tracking",
        **kwargs: Any,
    ):
        super().__init__(datastore, **kwargs)
        self.check_identifier_length(tracking_table_name)
        self.tracking_table_name = tracking_table_name
        self.tracking_table_exists: bool = False
        self.tracking_migration_previous: int | None = None
        self.tracking_migration_current: int | None = None
        self.table_migration_identifier = "__migration__"
        self.has_checked_for_multi_row_tracking_table: bool = False
        if self.datastore.single_row_tracking:
            # For single-row tracking.
            self.sql_create_statements.append(
                SQL(
                    "CREATE TABLE IF NOT EXISTS {0}.{1} ("
                    "context_name text, "
                    "notification_id bigint, "
                    "PRIMARY KEY "
                    "(context_name))"
                    "WITH ("
                    "    autovacuum_enabled = true,"
                    "    autovacuum_vacuum_threshold = 100000000,"
                    "    autovacuum_vacuum_scale_factor = 0.5,"
                    "    autovacuum_analyze_threshold = 1000,"
                    "    autovacuum_analyze_scale_factor = 0.01"
                    ")"
                ).format(
                    Identifier(self.datastore.schema),
                    Identifier(self.tracking_table_name),
                )
            )
            self.insert_tracking_info_statement = SQL(
                "INSERT INTO {0}.{1} "
                "VALUES (%(context_name)s, %(notification_id)s) "
                "ON CONFLICT (context_name) DO UPDATE "
                "SET notification_id = %(notification_id)s "
                "WHERE {0}.{1}.notification_id < %(notification_id)s "
                "RETURNING notification_id"
            ).format(
                Identifier(self.datastore.schema),
                Identifier(self.tracking_table_name),
            )
        else:
            # For legacy multi-row tracking.
            self.sql_create_statements.append(
                SQL(
                    "CREATE TABLE IF NOT EXISTS {0}.{1} ("
                    "context_name text, "
                    "notification_id bigint, "
                    "PRIMARY KEY "
                    "(context_name, notification_id))"
                    "WITH ("
                    "    autovacuum_enabled = true,"
                    "    autovacuum_vacuum_threshold = 100000000,"
                    "    autovacuum_vacuum_scale_factor = 0.5,"
                    "    autovacuum_analyze_threshold = 1000,"
                    "    autovacuum_analyze_scale_factor = 0.01"
                    ")"
                ).format(
                    Identifier(self.datastore.schema),
                    Identifier(self.tracking_table_name),
                )
            )
            self.insert_tracking_info_statement = SQL(
                "INSERT INTO {0}.{1} VALUES (%(context_name)s, %(notification_id)s)"
            ).format(
                Identifier(self.datastore.schema),
                Identifier(self.tracking_table_name),
            )

        self.max_tracked_position_statement = SQL(
            "SELECT MAX(notification_id) FROM {0}.{1} WHERE context_name=%s"
        ).format(
            Identifier(self.datastore.schema),
            Identifier(self.tracking_table_name),
        )

    @override
    def create_table(self) -> None:
        # Get the migration version.
        try:
            self.tracking_migration_current = self.tracking_migration_previous = (
                self.max_tracked_position(self.table_migration_identifier)
            )
        except ProgrammingError:
            pass
        else:
            self.tracking_table_exists = True
        super().create_table()
        if (
            not self.datastore.single_row_tracking
            and self.tracking_migration_current is not None
        ):
            msg = "Can't do multi-row tracking with single-row tracking table"
            raise OperationalError(msg)

    @override
    def _create_table(self, curs: Cursor[DictRow]) -> None:
        max_tracked_positions: dict[str, int] = {}
        if (
            self.datastore.single_row_tracking
            and self.tracking_table_exists
            and not self.tracking_migration_previous
        ):
            # Migrate the table.
            curs.execute(
                SQL("SET LOCAL lock_timeout = '{0}s'").format(
                    self.datastore.lock_timeout
                )
            )
            curs.execute(
                SQL("LOCK TABLE {0}.{1} IN ACCESS EXCLUSIVE MODE").format(
                    Identifier(self.datastore.schema),
                    Identifier(self.tracking_table_name),
                )
            )

            # Get all application names.
            context_names: list[str] = [
                select_row["context_name"]
                for select_row in curs.execute(
                    SQL("SELECT DISTINCT context_name FROM {0}.{1}").format(
                        Identifier(self.datastore.schema),
                        Identifier(self.tracking_table_name),
                    )
                )
            ]

            # Get max tracking ID for each application name.
            for context_name in context_names:
                curs.execute(self.max_tracked_position_statement, (context_name,))
                max_tracked_position_row = curs.fetchone()
                assert max_tracked_position_row is not None
                max_tracked_positions[context_name] = max_tracked_position_row["max"]
            # Rename the table.
            rename = f"bkup1_{self.tracking_table_name}"[: self.MAX_IDENTIFIER_LEN]
            drop_table_statement = SQL("ALTER TABLE {0}.{1} RENAME TO {2}").format(
                Identifier(self.datastore.schema),
                Identifier(self.tracking_table_name),
                Identifier(rename),
            )
            curs.execute(drop_table_statement)
        # Create the table.
        super()._create_table(curs)
        # Maybe insert migration tracking record and application tracking records.
        if self.datastore.single_row_tracking and (
            not self.tracking_table_exists
            or (self.tracking_table_exists and not self.tracking_migration_previous)
        ):
            # Assume we just created a table for single-row tracking.
            self._insert_tracking_info(
                curs, TrackingInfo(self.table_migration_identifier, 1)
            )
            self.tracking_migration_current = 1
            for context_name, max_tracked_position in max_tracked_positions.items():
                self._insert_tracking_info(
                    curs, TrackingInfo(context_name, max_tracked_position)
                )

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def insert_tracking_info(self, tracking: TrackingInfo) -> None:
        with self.datastore.transaction(commit=True) as curs:
            self._insert_tracking_info(curs, tracking)

    def _insert_tracking_info(
        self,
        curs: Cursor[DictRow],
        tracking: TrackingInfo,
    ) -> None:
        self._check_has_multi_row_tracking_table(curs)

        curs.execute(
            query=self.insert_tracking_info_statement,
            params={
                "context_name": tracking.context_name,
                "notification_id": tracking.position,
            },
            prepare=True,
        )
        if self.datastore.single_row_tracking:
            fetchone = curs.fetchone()
            if fetchone is None:
                msg = (
                    "Failed to record tracking for "
                    f"{tracking.context_name} {tracking.position}"
                )
                raise IntegrityError(msg)

    def _check_has_multi_row_tracking_table(self, c: Cursor[DictRow]) -> None:
        if (
            not self.datastore.single_row_tracking
            and not self.has_checked_for_multi_row_tracking_table
            and self._max_tracked_position(self.table_migration_identifier, c)
        ):
            msg = "Can't do multi-row tracking with single-row tracking table"
            raise ProgrammingError(msg)
        self.has_checked_for_multi_row_tracking_table = True

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def max_tracked_position(self, context_name: str) -> int | None:
        with self.datastore.get_connection() as conn, conn.cursor() as curs:
            return self._max_tracked_position(context_name, curs)

    def _max_tracked_position(
        self, context_name: str, curs: Cursor[DictRow]
    ) -> int | None:
        curs.execute(
            query=self.max_tracked_position_statement,
            params=(context_name,),
            prepare=True,
        )
        fetchone = curs.fetchone()
        assert fetchone is not None
        return fetchone["max"]

    @retry((InterfaceError, OperationalError), max_attempts=10, wait=0.2)
    @override
    def has_tracked_position(self, context_name: str, position: int | None) -> bool:
        return super().has_tracked_position(context_name, position)


class BasePostgresFactory(BaseInfrastructureFactory):
    """Base infrastructure factory managing a shared `PostgresDatastore`."""

    POSTGRES_DBNAME = "POSTGRES_DBNAME"
    POSTGRES_HOST = "POSTGRES_HOST"
    POSTGRES_PORT = "POSTGRES_PORT"
    POSTGRES_USER = "POSTGRES_USER"
    POSTGRES_PASSWORD = "POSTGRES_PASSWORD"  # noqa: S105
    POSTGRES_GET_PASSWORD_TOPIC = "POSTGRES_GET_PASSWORD_TOPIC"  # noqa: S105
    POSTGRES_CONNECT_TIMEOUT = "POSTGRES_CONNECT_TIMEOUT"
    POSTGRES_CONN_MAX_AGE = "POSTGRES_CONN_MAX_AGE"
    POSTGRES_PRE_PING = "POSTGRES_PRE_PING"
    POSTGRES_MAX_WAITING = "POSTGRES_MAX_WAITING"
    POSTGRES_LOCK_TIMEOUT = "POSTGRES_LOCK_TIMEOUT"
    POSTGRES_POOL_SIZE = "POSTGRES_POOL_SIZE"
    POSTGRES_MAX_OVERFLOW = "POSTGRES_MAX_OVERFLOW"
    POSTGRES_IDLE_TX_TIMEOUT = "POSTGRES_IDLE_TX_TIMEOUT"
    POSTGRES_SCHEMA = "POSTGRES_SCHEMA"
    POSTGRES_SINGLE_ROW_TRACKING = "SINGLE_ROW_TRACKING"
    POSTGRES_ENABLE_DB_FUNCTIONS = "POSTGRES_ENABLE_DB_FUNCTIONS"
    CREATE_TABLE = "CREATE_TABLE"

    def __init__(self, env: Environment):
        super().__init__(env)
        dbname = self.env.get(self.POSTGRES_DBNAME)
        if dbname is None:
            msg = (
                "Postgres database name not found "
                "in environment with key "
                f"'{self.POSTGRES_DBNAME}'"
            )
            # TODO: Indicate both keys here, also for other environment variables.
            # ) + " or ".join(
            #   [f"'{key}'" for key in self.env.create_keys(self.POSTGRES_DBNAME)]
            # )
            raise OSError(msg)

        host = self.env.get(self.POSTGRES_HOST)
        if host is None:
            msg = (
                "Postgres host not found "
                "in environment with key "
                f"'{self.POSTGRES_HOST}'"
            )
            raise OSError(msg)

        port = self.env.get(self.POSTGRES_PORT) or "5432"

        user = self.env.get(self.POSTGRES_USER)
        if user is None:
            msg = (
                "Postgres user not found "
                "in environment with key "
                f"'{self.POSTGRES_USER}'"
            )
            raise OSError(msg)

        get_password_func = None
        get_password_topic = self.env.get(self.POSTGRES_GET_PASSWORD_TOPIC)
        if not get_password_topic:
            password = self.env.get(self.POSTGRES_PASSWORD)
            if password is None:
                msg = (
                    "Postgres password not found "
                    "in environment with key "
                    f"'{self.POSTGRES_PASSWORD}'"
                )
                raise OSError(msg)
        else:
            get_password_func = resolve_topic(get_password_topic)
            password = ""

        connect_timeout = 30
        connect_timeout_str = self.env.get(self.POSTGRES_CONNECT_TIMEOUT)
        if connect_timeout_str:
            try:
                connect_timeout = int(connect_timeout_str)
            except ValueError:
                msg = (
                    "Postgres environment value for key "
                    f"'{self.POSTGRES_CONNECT_TIMEOUT}' is invalid. "
                    "If set, an integer or empty string is expected: "
                    f"'{connect_timeout_str}'"
                )
                raise OSError(msg) from None

        idle_in_transaction_session_timeout_str = (
            self.env.get(self.POSTGRES_IDLE_TX_TIMEOUT) or "5"
        )

        try:
            idle_in_transaction_session_timeout = int(
                idle_in_transaction_session_timeout_str
            )
        except ValueError:
            msg = (
                "Postgres environment value for key "
                f"'{self.POSTGRES_IDLE_TX_TIMEOUT}' is invalid. "
                "If set, an integer or empty string is expected: "
                f"'{idle_in_transaction_session_timeout_str}'"
            )
            raise OSError(msg) from None

        pool_size = 5
        pool_size_str = self.env.get(self.POSTGRES_POOL_SIZE)
        if pool_size_str:
            try:
                pool_size = int(pool_size_str)
            except ValueError:
                msg = (
                    "Postgres environment value for key "
                    f"'{self.POSTGRES_POOL_SIZE}' is invalid. "
                    "If set, an integer or empty string is expected: "
                    f"'{pool_size_str}'"
                )
                raise OSError(msg) from None

        pool_max_overflow = 10
        pool_max_overflow_str = self.env.get(self.POSTGRES_MAX_OVERFLOW)
        if pool_max_overflow_str:
            try:
                pool_max_overflow = int(pool_max_overflow_str)
            except ValueError:
                msg = (
                    "Postgres environment value for key "
                    f"'{self.POSTGRES_MAX_OVERFLOW}' is invalid. "
                    "If set, an integer or empty string is expected: "
                    f"'{pool_max_overflow_str}'"
                )
                raise OSError(msg) from None

        max_waiting = 0
        max_waiting_str = self.env.get(self.POSTGRES_MAX_WAITING)
        if max_waiting_str:
            try:
                max_waiting = int(max_waiting_str)
            except ValueError:
                msg = (
                    "Postgres environment value for key "
                    f"'{self.POSTGRES_MAX_WAITING}' is invalid. "
                    "If set, an integer or empty string is expected: "
                    f"'{max_waiting_str}'"
                )
                raise OSError(msg) from None

        conn_max_age = 60 * 60.0
        conn_max_age_str = self.env.get(self.POSTGRES_CONN_MAX_AGE)
        if conn_max_age_str:
            try:
                conn_max_age = float(conn_max_age_str)
            except ValueError:
                msg = (
                    "Postgres environment value for key "
                    f"'{self.POSTGRES_CONN_MAX_AGE}' is invalid. "
                    "If set, a float or empty string is expected: "
                    f"'{conn_max_age_str}'"
                )
                raise OSError(msg) from None

        pre_ping = strtobool(self.env.get(self.POSTGRES_PRE_PING) or "no")

        lock_timeout_str = self.env.get(self.POSTGRES_LOCK_TIMEOUT) or "0"

        try:
            lock_timeout = int(lock_timeout_str)
        except ValueError:
            msg = (
                "Postgres environment value for key "
                f"'{self.POSTGRES_LOCK_TIMEOUT}' is invalid. "
                "If set, an integer or empty string is expected: "
                f"'{lock_timeout_str}'"
            )
            raise OSError(msg) from None

        schema = self.env.get(self.POSTGRES_SCHEMA) or ""

        single_row_tracking = strtobool(
            self.env.get(self.POSTGRES_SINGLE_ROW_TRACKING, "t")
        )

        enable_db_functions = strtobool(
            self.env.get(self.POSTGRES_ENABLE_DB_FUNCTIONS) or "no"
        )

        self.datastore = PostgresDatastore(
            dbname=dbname,
            host=host,
            port=port,
            user=user,
            password=password,
            connect_timeout=connect_timeout,
            idle_in_transaction_session_timeout=idle_in_transaction_session_timeout,
            pool_size=pool_size,
            max_overflow=pool_max_overflow,
            max_waiting=max_waiting,
            conn_max_age=conn_max_age,
            pre_ping=pre_ping,
            lock_timeout=lock_timeout,
            schema=schema,
            get_password_func=get_password_func,
            single_row_tracking=single_row_tracking,
            enable_db_functions=enable_db_functions,
        )

    def env_create_table(self) -> bool:
        return strtobool(self.env.get(self.CREATE_TABLE) or "yes")

    @override
    def close(self) -> None:
        with contextlib.suppress(AttributeError):
            self.datastore.close()
