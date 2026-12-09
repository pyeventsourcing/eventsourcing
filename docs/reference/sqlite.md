# SQLite

The `eventsourcing.sqlite` module implements storage with [SQLite](https://www.sqlite.org).


## Datastore
```{eval-rst}
.. autoclass:: eventsourcing.sqlite.SQLiteDatastore

.. autoclass:: eventsourcing.sqlite.SQLiteConnection

.. autoclass:: eventsourcing.sqlite.SQLiteConnectionPool

.. autoclass:: eventsourcing.sqlite.SQLiteTransaction

.. autoclass:: eventsourcing.sqlite.SQLiteCursor
```

## Recorders
```{eval-rst}
.. autoclass:: eventsourcing.sqlite.SQLiteRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteTrackingRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteAggregateRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteApplicationRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteProcessRecorder
```

## Factory
```{eval-rst}
.. autoclass:: eventsourcing.sqlite.SQLiteFactoryStreams
```
