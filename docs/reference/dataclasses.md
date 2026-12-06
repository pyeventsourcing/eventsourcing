# Dataclasses

The `eventsourcing.dataclasses` module implements modeling with the Python dataclasses.


## Events

```{eval-rst}
.. autoclass:: eventsourcing.dataclasses.Immutable
.. autoclass:: eventsourcing.dataclasses.Decision
.. autoclass:: eventsourcing.dataclasses.Transcoder
.. autoclass:: eventsourcing.dataclasses.application.WithTranscoder
```

## DCB Abstractions

```{eval-rst}
.. autoclass:: eventsourcing.dataclasses.CommandSlice
.. autoclass:: eventsourcing.dataclasses.QuerySlice
.. autoclass:: eventsourcing.dataclasses.EnduringObject
.. autoclass:: eventsourcing.dataclasses.Group
.. autoclass:: eventsourcing.dataclasses.DcbApplication
.. autoclass:: eventsourcing.dataclasses.DcbReadModelPolicy
```

## Aggregates

```{eval-rst}
.. autoclass:: eventsourcing.dataclasses.ImmutableAggregate
.. autoclass:: eventsourcing.dataclasses.ImmutableAggregateSnapshot
.. autoclass:: eventsourcing.dataclasses.MutableAggregateSnapshot
.. autoclass:: eventsourcing.dataclasses.Aggregate
.. autoclass:: eventsourcing.dataclasses.AggregateState
.. autoclass:: eventsourcing.dataclasses.AggregatesApplication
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
