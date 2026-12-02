# DCB Recorders

Low-level storage interfaces and implementations for Dynamic Consistency Boundaries (DCB).

## Data Types

```{eval-rst}
.. autoclass:: eventsourcing.dcb.api.DcbEvent
   :members:

.. autoclass:: eventsourcing.dcb.api.DcbSequencedEvent
   :members:

.. autoclass:: eventsourcing.dcb.api.DcbQueryItem
   :members:

.. autoclass:: eventsourcing.dcb.api.DcbQuery
   :members:

.. autoclass:: eventsourcing.dcb.api.DcbAppendCondition
   :members:
```

## Recorder Interfaces

```{eval-rst}
.. autoclass:: eventsourcing.dcb.api.DcbRecorder
   :members:
   :inherited-members: TrackingRecorder

.. autoclass:: eventsourcing.dcb.api.DcbReadResponse
   :members:

.. autoclass:: eventsourcing.dcb.api.DcbSubscription
   :members:
```

## Implementations

### In-Memory (POPO)

```{eval-rst}
.. autoclass:: eventsourcing.dcb.popo.POPODcbRecorder

.. autoclass:: eventsourcing.dcb.popo.POPODcbFactory
```

### PostgreSQL (Two-Table)

```{eval-rst}
.. autoclass:: eventsourcing.dcb.postgres_tt.PostgresDcbRecorderTT

.. autoclass:: eventsourcing.dcb.postgres_tt.PostgresTTDcbFactory
```

### UmaDB

```{eval-rst}
.. autoclass:: eventsourcing_umadb.recorders.UmaDbDcbRecorder
```
