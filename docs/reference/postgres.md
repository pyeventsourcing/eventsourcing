# PostgreSQL

The `eventsourcing.postgres` module implements storage with [PostgreSQL](https://www.postgresql.org).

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

## Factories
```{eval-rst}
.. autoclass:: eventsourcing.postgres.common.BasePostgresFactory

.. autoclass:: eventsourcing.postgres.PostgresFactoryStreams

.. autoclass:: eventsourcing.postgres.PostgresFactoryDcb
```

