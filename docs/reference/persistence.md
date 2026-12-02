# Persistence & Recorders

Storage interfaces, event stores, mappers (`eventsourcing.persistence`), and database recorder implementations.

## Core Persistence Interfaces (`eventsourcing.persistence`)

### Shared Primitives

```{eval-rst}
.. autoclass:: eventsourcing.persistence.common.Recorder

.. autoclass:: eventsourcing.persistence.common.TrackingRecorder

.. autoclass:: eventsourcing.persistence.common.Tracking

.. autoclass:: eventsourcing.persistence.common.Transcoder

.. autoclass:: eventsourcing.persistence.common.Compressor

.. autoclass:: eventsourcing.persistence.common.Cipher

.. autoclass:: eventsourcing.persistence.common.BaseInfrastructureFactory
```

### DCB Storage & Recorders

```{eval-rst}
.. autoclass:: eventsourcing.persistence.dcb.DcbEvent

.. autoclass:: eventsourcing.persistence.dcb.DcbSequencedEvent

.. autoclass:: eventsourcing.persistence.dcb.DcbQueryItem

.. autoclass:: eventsourcing.persistence.dcb.DcbQuery

.. autoclass:: eventsourcing.persistence.dcb.DcbAppendCondition

.. autoclass:: eventsourcing.persistence.dcb.DcbRecorder

.. autoclass:: eventsourcing.persistence.dcb.DcbReadResponse

.. autoclass:: eventsourcing.persistence.dcb.DcbSubscription

.. autoclass:: eventsourcing.persistence.dcb.DcbListenNotifySubscription

.. autoclass:: eventsourcing.persistence.dcb.DcbEventStore

.. autoclass:: eventsourcing.persistence.dcb.TaggedEventMapper

.. autoclass:: eventsourcing.persistence.dcb.DcbInfrastructureFactory
```

### Stream Storage & Recorders

```{eval-rst}
.. autoclass:: eventsourcing.persistence.streams.StoredEvent

.. autoclass:: eventsourcing.persistence.streams.Notification

.. autoclass:: eventsourcing.persistence.streams.Recording

.. autoclass:: eventsourcing.persistence.streams.AggregateRecorder

.. autoclass:: eventsourcing.persistence.streams.ApplicationRecorder

.. autoclass:: eventsourcing.persistence.streams.ProcessRecorder

.. autoclass:: eventsourcing.persistence.streams.EventStore

.. autoclass:: eventsourcing.persistence.streams.Mapper

.. autoclass:: eventsourcing.persistence.streams.StreamEventMapper

.. autoclass:: eventsourcing.persistence.streams.InfrastructureFactory
```

## In-Memory Backend (`eventsourcing.popo`)

```{eval-rst}
.. autoclass:: eventsourcing.popo.POPODcbRecorder

.. autoclass:: eventsourcing.popo.POPODcbFactory

.. autoclass:: eventsourcing.popo.POPOAggregateRecorder

.. autoclass:: eventsourcing.popo.POPOApplicationRecorder

.. autoclass:: eventsourcing.popo.POPOTrackingRecorder

.. autoclass:: eventsourcing.popo.POPOProcessRecorder

.. autoclass:: eventsourcing.popo.POPOFactory
```

## PostgreSQL Backend (`eventsourcing.postgres`)

```{eval-rst}
.. autoclass:: eventsourcing.postgres.PostgresDatastore

.. autoclass:: eventsourcing.postgres.PostgresDcbRecorder

.. autoclass:: eventsourcing.postgres.PostgresDcbFactory

.. autoclass:: eventsourcing.postgres.PostgresAggregateRecorder

.. autoclass:: eventsourcing.postgres.PostgresApplicationRecorder

.. autoclass:: eventsourcing.postgres.PostgresTrackingRecorder

.. autoclass:: eventsourcing.postgres.PostgresProcessRecorder

.. autoclass:: eventsourcing.postgres.PostgresFactory
```

## SQLite Backend (`eventsourcing.sqlite`)

```{eval-rst}
.. autoclass:: eventsourcing.sqlite.SQLiteDatastore

.. autoclass:: eventsourcing.sqlite.SQLiteAggregateRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteApplicationRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteTrackingRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteProcessRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteFactory
```

## UmaDB Backend (`eventsourcing_umadb`)

```{eval-rst}

.. autoclass:: eventsourcing_umadb.recorders.UmaDbDcbRecorder

```
