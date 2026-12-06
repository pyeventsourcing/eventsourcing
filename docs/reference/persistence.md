# Persistence

## Abstract Base

Storage interfaces.

```{eval-rst}
.. autoclass:: eventsourcing.persistence.common.ClosingContextManager

.. autoclass:: eventsourcing.persistence.common.AbstractCursor

.. autoclass:: eventsourcing.persistence.common.AbstractConnection

.. autoclass:: eventsourcing.persistence.common.AbstractConnectionPool

.. autoclass:: eventsourcing.persistence.common.Recorder

.. autoclass:: eventsourcing.persistence.common.AbstractTrackingRecorder

.. autoclass:: eventsourcing.persistence.common.TrackingInfo

.. autoclass:: eventsourcing.persistence.common.AbstractTranscoder

.. autoclass:: eventsourcing.persistence.common.AbstractCompressor

.. autoclass:: eventsourcing.persistence.common.AbstractCipher

.. autoclass:: eventsourcing.persistence.streams.AbstractMapper

.. autoclass:: eventsourcing.persistence.common.BaseInfrastructureFactory
```

## DCB Storage

```{eval-rst}
.. autoclass:: eventsourcing.persistence.dcb.DcbEvent

.. autoclass:: eventsourcing.persistence.dcb.DcbSequencedEvent

.. autoclass:: eventsourcing.persistence.dcb.DcbQueryItem

.. autoclass:: eventsourcing.persistence.dcb.DcbQuery

.. autoclass:: eventsourcing.persistence.dcb.DcbAppendCondition

.. autoclass:: eventsourcing.persistence.dcb.AbstractDcbRecorder

.. autoclass:: eventsourcing.persistence.dcb.AbstractDcbReadResponse

.. autoclass:: eventsourcing.persistence.dcb.SimpleDcbReadResponse

.. autoclass:: eventsourcing.persistence.dcb.AbstractDcbSubscription

.. autoclass:: eventsourcing.persistence.dcb.DcbListenNotifySubscription

.. autoclass:: eventsourcing.persistence.dcb.DcbEventStore

.. autoclass:: eventsourcing.persistence.dcb.TaggedDecisionMapper

.. autoclass:: eventsourcing.persistence.dcb.DcbInfrastructureFactory
```

## Streams Storage

```{eval-rst}
.. autoclass:: eventsourcing.persistence.streams.StoredEvent

.. autoclass:: eventsourcing.persistence.streams.Notification

.. autoclass:: eventsourcing.persistence.streams.AbstractAggregateRecorder

.. autoclass:: eventsourcing.persistence.streams.AbstractApplicationRecorder

.. autoclass:: eventsourcing.persistence.streams.AbstractProcessRecorder

.. autoclass:: eventsourcing.persistence.streams.AbstractApplicationRecorderSubscription

.. autoclass:: eventsourcing.persistence.streams.ListenNotifyApplicationRecorderSubscription

.. autoclass:: eventsourcing.persistence.streams.EventStore

.. autoclass:: eventsourcing.persistence.streams.StreamedDecisionMapper

.. autoclass:: eventsourcing.persistence.streams.InfrastructureFactory
```
