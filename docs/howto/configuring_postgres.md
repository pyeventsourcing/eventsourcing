# How to Configure PostgreSQL


The [`eventsourcing.postgres`](../reference/postgres.md) persistence module provides production-ready storage
including connection pooling, atomic tracking, and real-time `LISTEN`/`NOTIFY` subscriptions, for
both [DCB and stream-based applications](../reference/applications.md).

## Installation

Install the `postgres` extra alongside your preferred Psycopg `libpq` backend.

With `pip`:

```bash
# Development and testing (pre-built binary, no system libpq required)
pip install "eventsourcing[postgres]" "psycopg[binary]"

# Production (compiled C extension, requires system libpq and build tools)
pip install "eventsourcing[postgres]" "psycopg[c]"
```

With `uv` or `poetry`, keep `eventsourcing[postgres]` in your main dependencies and separate the two Psycopg backends into `dev` and `prod` dependency groups so local development doesn't require C build tools:

```bash
# uv
uv add "eventsourcing[postgres]"
uv add --dev "psycopg[binary]"
uv add --group prod "psycopg[c]"
# Dev: uv sync  |  Prod: uv sync --no-dev --group prod
```

```bash
# poetry
poetry add "eventsourcing[postgres]"
poetry add --group dev "psycopg[binary]"
poetry add --group prod --optional "psycopg[c]"
# Dev: poetry install  |  Prod: poetry install --without dev --with prod
```

Following the [Psycopg installation guidelines](https://www.psycopg.org/psycopg3/docs/basic/install.html#pure-python-installation), `eventsourcing[postgres]` depends only on `psycopg[pool]` (pure Python) rather than forcing a binary wheel. Both `psycopg[binary]` and `psycopg[c]` provide the same C-extension performance, but `psycopg[c]` is recommended for production because it dynamically links against your host's `libpq` and `OpenSSL`—ensuring you receive OS security patches automatically, avoiding bundled-library conflicts with other C-backed packages (such as `cryptography`), and integrating cleanly with system-level TLS certificate stores and authentication (e.g. Kerberos/GSSAPI or LDAP). If you install `eventsourcing[postgres]` without either extra, ensure `libpq` is installed on your system.

## Basic configuration

Set `PERSISTENCE_MODULE` to `"eventsourcing.postgres"` along with your database connection details, for example when
using a {py:class}`~eventsourcing.pydantic.DcbApplication`.

```python
from eventsourcing.pydantic import DcbApplication

app = DcbApplication(
    env={
        "PERSISTENCE_MODULE": "eventsourcing.postgres",
        "POSTGRES_DBNAME": "mydb",
        "POSTGRES_HOST": "127.0.0.1",
        "POSTGRES_PORT": "5432",
        "POSTGRES_USER": "eventsourcing",
        "POSTGRES_PASSWORD": "eventsourcing",
    }
)
```

The exact same environment variables work for
{py:class}`~eventsourcing.pydantic.AggregatesApplication`,
 [read-models backed by a DCB application](eventsourcing.pydantic.DownstreamDcbPolicy),
[read-models backed by an aggregates application](eventsourcing.pydantic.DownstreamAggregatesPolicy),
and [non-event-sourced read-models](eventsourcing.projection.ReadModelPolicy) backed by a subclass of {py:class}`~eventsourcing.postgres.common.PostgresTrackingRecorder`.

You can also set them as OS environment variables instead of passing `env`.

## Environment variables reference

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `PERSISTENCE_MODULE` | Yes | `eventsourcing.popo` | Set `eventsourcing.postgres`. |
| `POSTGRES_DBNAME` | Yes | — | PostgreSQL database name. |
| `POSTGRES_HOST` | Yes | — | Database server host. |
| `POSTGRES_PORT` | No | `5432` | Database server port. |
| `POSTGRES_USER` | Yes | — | Database username. |
| `POSTGRES_PASSWORD` | Yes* | — | Database password (*not required if `POSTGRES_GET_PASSWORD_TOPIC` is set). |
| `POSTGRES_GET_PASSWORD_TOPIC` | No | — | Topic (`"module:func"`) of a zero-argument callable returning a fresh password on each new connection (useful for rotating credentials such as AWS RDS IAM tokens). |
| `POSTGRES_SCHEMA` | No | `public` | Schema in which tables, types, and functions are created. |
| `CREATE_TABLE` | No | `yes` | Automatically create tables, indexes, composite types, and functions on startup. Set to `"no"` if managing schemas via migrations. |
| `POSTGRES_POOL_SIZE` | No | `5` | Minimum number of connections maintained in the pool. |
| `POSTGRES_MAX_OVERFLOW` | No | `10` | Maximum extra connections above `POSTGRES_POOL_SIZE` (`max_size = pool_size + max_overflow`). |
| `POSTGRES_MAX_WAITING` | No | `0` | Maximum queued requests waiting for a connection (`"0"` = unlimited). |
| `POSTGRES_CONNECT_TIMEOUT` | No | `30` | Timeout in seconds when acquiring a connection from the pool. |
| `POSTGRES_CONN_MAX_AGE` | No | `3600.0` | Maximum lifetime of a pooled connection in seconds before it is recycled. |
| `POSTGRES_PRE_PING` | No | `no` | Test pooled connections before checkout (`"yes"` / `"no"`). |
| `POSTGRES_IDLE_TX_TIMEOUT` | No | `5` | Idle-in-transaction session timeout in seconds (`"0"` disables). |
| `POSTGRES_LOCK_TIMEOUT` | No | `0` | Lock timeout in seconds used during exclusive table locks (`"0"` disables). |
| `SINGLE_ROW_TRACKING` | No | `t` | Store one tracking row per upstream context (`"t"`). Set to `"f"` for legacy multi-row tracking. |
| `POSTGRES_ENABLE_DB_FUNCTIONS` | No | `no` | For stream-based applications, insert events via the `<events_table>_insert_events` PL/pgSQL function instead of pipelined SQL. |

## Dynamic passwords (e.g., IAM authentication)

For short-lived database tokens, point `POSTGRES_GET_PASSWORD_TOPIC` to a callable that returns the current password string:

```python
app = DcbApplication(
    env={
        "PERSISTENCE_MODULE": "eventsourcing.postgres",
        "POSTGRES_DBNAME": "mydb",
        "POSTGRES_HOST": "my-db.example.com",
        "POSTGRES_USER": "app_user",
        "POSTGRES_GET_PASSWORD_TOPIC": "myapp.db:get_rds_auth_token",
    }
)
```

## Context-prefixed settings and table names

Because `Environment` checks context-prefixed variables before unprefixed ones, you can point different applications at different databases or schemas in the same process:

```bash
ORDERS_POSTGRES_SCHEMA="orders"
BILLING_POSTGRES_SCHEMA="billing"
POSTGRES_DBNAME="mydb"
POSTGRES_HOST="127.0.0.1"
POSTGRES_USER="eventsourcing"
POSTGRES_PASSWORD="eventsourcing"
```

Table names are derived automatically from the application's lower-case context name (e.g. `orders` for `OrdersApp`):

* **DCB (`DcbApplication`):** `<context>_events`, `<context>_events_tags`, and `<context>_tracking`
  (defaults: `dcb_events`, `dcb_events_tags`, `dcb_tracking`).
* **Streams (`AggregatesApplication`):** `<context>_events`, `<context>_snapshots`, and `<context>_tracking` (defaults: `stored_events`, `stored_snapshots`, `notification_tracking`).

See the [PostgreSQL reference](../reference/postgres.md) for recorder and datastore classes.
