# Dataclasses

The `eventsourcing.dataclasses` module implements decisions with the Python Standard Library.


## Common

```{eval-rst}
.. autoclass:: eventsourcing.dataclasses.Immutable
.. autoclass:: eventsourcing.dataclasses.Decision
.. autoclass:: eventsourcing.dataclasses.Transcoder
```

## DCB

```{eval-rst}
.. autoclass:: eventsourcing.dataclasses.DcbApplication
.. autoclass:: eventsourcing.dataclasses.CommandSlice
.. autoclass:: eventsourcing.dataclasses.QuerySlice
.. autoclass:: eventsourcing.dataclasses.EnduringObject
.. autoclass:: eventsourcing.dataclasses.Group
.. autoclass:: eventsourcing.dataclasses.DcbReadModelPolicy
```

## Aggregates

```{eval-rst}
.. autoclass:: eventsourcing.dataclasses.AggregatesApplication
.. autoclass:: eventsourcing.dataclasses.ImmutableAggregate
.. autoclass:: eventsourcing.dataclasses.ImmutableAggregateSnapshot
.. autoclass:: eventsourcing.dataclasses.MutableAggregateSnapshot
.. autoclass:: eventsourcing.dataclasses.Aggregate
.. autoclass:: eventsourcing.dataclasses.AggregateState
.. autoclass:: eventsourcing.dataclasses.AggregatesReadModelPolicy
```

## Legacy JSON Transcoding

```{eval-rst}
.. autoclass:: eventsourcing.dataclasses.legacy.LegacyJSONTranscoder

.. autoclass:: eventsourcing.dataclasses.legacy.Transcoding

.. autoclass:: eventsourcing.dataclasses.legacy.UUIDAsHex

.. autoclass:: eventsourcing.dataclasses.legacy.DecimalAsStr

.. autoclass:: eventsourcing.dataclasses.legacy.DatetimeAsISO
```
