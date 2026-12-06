# Msgspec

The `eventsourcing.msgspec` module implements decisions with [msgspec](https://msgspec.dev/structs).

## Common

```{eval-rst}
.. autoclass:: eventsourcing.msgspec.Immutable
.. autoclass:: eventsourcing.msgspec.Decision
.. autoclass:: eventsourcing.msgspec.Transcoder
```

## DCB

```{eval-rst}
.. autoclass:: eventsourcing.msgspec.DcbApplication
.. autoclass:: eventsourcing.msgspec.CommandSlice
.. autoclass:: eventsourcing.msgspec.QuerySlice
.. autoclass:: eventsourcing.msgspec.EnduringObject
.. autoclass:: eventsourcing.msgspec.Group
.. autoclass:: eventsourcing.msgspec.DcbReadModelPolicy
```

## Aggregates

```{eval-rst}
.. autoclass:: eventsourcing.msgspec.AggregatesApplication
.. autoclass:: eventsourcing.msgspec.ImmutableAggregate
.. autoclass:: eventsourcing.msgspec.ImmutableAggregateSnapshot
.. autoclass:: eventsourcing.msgspec.MutableAggregateSnapshot
.. autoclass:: eventsourcing.msgspec.Aggregate
.. autoclass:: eventsourcing.msgspec.AggregateState
.. autoclass:: eventsourcing.msgspec.AggregatesReadModelPolicy
```
