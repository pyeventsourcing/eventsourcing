# PostgreSQL

The `eventsourcing.postgres` module implements recorders with [PostgreSQL](https://www.postgresql.org).

## Datastore
```{eval-rst}
.. autoclass:: eventsourcing.postgres.PostgresDatastore

```

## Recorders
```{eval-rst}
.. autoclass:: eventsourcing.postgres.PostgresRecorder

.. autoclass:: eventsourcing.postgres.PostgresTrackingRecorder

.. autoclass:: eventsourcing.postgres.PostgresDcbRecorder

.. autoclass:: eventsourcing.postgres.dcb.PostgresDcbSubscription

.. autoclass:: eventsourcing.postgres.PostgresAggregateRecorder

.. autoclass:: eventsourcing.postgres.PostgresApplicationRecorder

.. autoclass:: eventsourcing.postgres.streams.PostgresApplicationSubscription

.. autoclass:: eventsourcing.postgres.PostgresProcessRecorder
```

## Factory
```{eval-rst}
.. autoclass:: eventsourcing.postgres.streams.BasePostgresFactory

.. autoclass:: eventsourcing.postgres.PostgresFactory

.. autoclass:: eventsourcing.postgres.PostgresDcbFactory
```

