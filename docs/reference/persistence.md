# Persistence

Storage interfaces, event stores, mappers (`eventsourcing.persistence`), and database recorder implementations.

## Core Interfaces (`eventsourcing.persistence`)

### Shared Primitives

```{eval-rst}
.. autoclass:: eventsourcing.persistence.common.Recorder

.. autoclass:: eventsourcing.persistence.common.AbstractTrackingRecorder

.. autoclass:: eventsourcing.persistence.common.TrackingInfo

.. autoclass:: eventsourcing.persistence.common.AbstractTranscoder

.. autoclass:: eventsourcing.persistence.common.AbstractCompressor

.. autoclass:: eventsourcing.persistence.common.AbstractCipher

.. autoclass:: eventsourcing.persistence.common.BaseInfrastructureFactory
```

### Dynamic Consistency Boundaries

```{eval-rst}
.. autoclass:: eventsourcing.persistence.dcb.DcbEvent

.. autoclass:: eventsourcing.persistence.dcb.DcbSequencedEvent

.. autoclass:: eventsourcing.persistence.dcb.DcbQueryItem

.. autoclass:: eventsourcing.persistence.dcb.DcbQuery

.. autoclass:: eventsourcing.persistence.dcb.DcbAppendCondition

.. autoclass:: eventsourcing.persistence.dcb.AbstractDcbRecorder

.. autoclass:: eventsourcing.persistence.dcb.AbstractDcbReadResponse

.. autoclass:: eventsourcing.persistence.dcb.AbstractDcbSubscription

.. autoclass:: eventsourcing.persistence.dcb.DcbListenNotifySubscription

.. autoclass:: eventsourcing.persistence.dcb.DcbEventStore

.. autoclass:: eventsourcing.persistence.dcb.TaggedEventMapper

.. autoclass:: eventsourcing.persistence.dcb.DcbInfrastructureFactory
```

### Stream-Based Persistence

```{eval-rst}
.. autoclass:: eventsourcing.persistence.streams.StoredEvent

.. autoclass:: eventsourcing.persistence.streams.Notification

.. autoclass:: eventsourcing.persistence.streams.AbstractAggregateRecorder

.. autoclass:: eventsourcing.persistence.streams.AbstractApplicationRecorder

.. autoclass:: eventsourcing.persistence.streams.AbstractProcessRecorder

.. autoclass:: eventsourcing.persistence.streams.EventStore

.. autoclass:: eventsourcing.persistence.streams.AbstractMapper

.. autoclass:: eventsourcing.persistence.streams.StreamEventMapper

.. autoclass:: eventsourcing.persistence.streams.InfrastructureFactory
```

## In-Memory (`eventsourcing.popo`)

```{eval-rst}
.. autoclass:: eventsourcing.popo.POPODcbRecorder

.. autoclass:: eventsourcing.popo.POPODcbFactory

.. autoclass:: eventsourcing.popo.POPOAggregateRecorder

.. autoclass:: eventsourcing.popo.POPOApplicationRecorder

.. autoclass:: eventsourcing.popo.POPOTrackingRecorder

.. autoclass:: eventsourcing.popo.POPOProcessRecorder

.. autoclass:: eventsourcing.popo.POPOFactory
```

## PostgreSQL (`eventsourcing.postgres`)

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

## SQLite (`eventsourcing.sqlite`)

```{eval-rst}
.. autoclass:: eventsourcing.sqlite.SQLiteDatastore

.. autoclass:: eventsourcing.sqlite.SQLiteAggregateRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteApplicationRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteTrackingRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteProcessRecorder

.. autoclass:: eventsourcing.sqlite.SQLiteFactory
```

## UmaDB (`eventsourcing_umadb`)

```{eval-rst}

.. autoclass:: eventsourcing_umadb.recorders.UmaDBRecorder

```
