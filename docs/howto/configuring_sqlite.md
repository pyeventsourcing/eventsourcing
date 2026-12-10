# How to Configure SQLite

`eventsourcing.sqlite` provides zero-dependency persistence for **stream-based** applications (`AggregatesApplication`) and tracking read models (`SQLiteTrackingRecorder`), using Python's standard-library `sqlite3` module.

```{note}
`eventsourcing.sqlite` supports stream-based applications and tracking recorders, but does not support `DcbApplication` or database-level push subscriptions (`subscribe()`). For DCB or `EventProcessor` subscriptions, use `eventsourcing.postgres`, `eventsourcing_umadb`, or `eventsourcing.popo`.
```

## Basic configuration

Set `PERSISTENCE_MODULE` to `"eventsourcing.sqlite"` and provide `SQLITE_DBNAME`:

```python
from eventsourcing.pydantic import AggregatesApplication

app = AggregatesApplication(
    env={
        "PERSISTENCE_MODULE": "eventsourcing.sqlite",
        "SQLITE_DBNAME": "/path/to/events.sqlite",
    }
)
```

For file-based databases, `SQLiteConnectionPool` automatically enables SQLite **WAL (Write-Ahead Logging)** mode so readers and writers can operate concurrently.

## In-memory SQLite databases

For fast local tests, set `SQLITE_DBNAME` to `":memory:"` (or a named shared-cache URI such as `"file:mydb?mode=memory&cache=shared"`):

```python
app = AggregatesApplication(
    env={
        "PERSISTENCE_MODULE": "eventsourcing.sqlite",
        "SQLITE_DBNAME": ":memory:",
    }
)
```

## Environment variables reference

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `PERSISTENCE_MODULE` | Yes | — | Set to `"eventsourcing.sqlite"`. |
| `SQLITE_DBNAME` | Yes | — | Path to the SQLite database file, `":memory:"`, or a SQLite URI. |
| `SQLITE_LOCK_TIMEOUT` | No | `5` | Lock wait timeout in seconds when the database is busy. |
| `CREATE_TABLE` | No | `"yes"` | Automatically create tables (`stored_events`, `stored_snapshots`, `tracking`) on startup. Set to `"no"` to manage schemas externally. |
| `SINGLE_ROW_TRACKING` | No | `"t"` | Store one tracking row per upstream context (`"t"`). Set to `"f"` for legacy multi-row tracking. |

## Per-application database files

Because `Environment` resolves context-prefixed variables before unprefixed ones, you can give each application its own SQLite file in the same process:

```bash
PERSISTENCE_MODULE="eventsourcing.sqlite"
ORDERS_SQLITE_DBNAME="/var/data/orders.sqlite"
BILLING_SQLITE_DBNAME="/var/data/billing.sqlite"
```

See the [SQLite reference](../reference/sqlite.md) for recorder and datastore classes.
