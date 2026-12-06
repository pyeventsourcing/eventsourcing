# Msgspec

The `eventsourcing.msgspec` module implements modeling with [msgspec](https://msgspec.dev/structs).

## Events

```{eval-rst}
.. autoclass:: eventsourcing.msgspec.Immutable
.. autoclass:: eventsourcing.msgspec.Decision
.. autoclass:: eventsourcing.msgspec.Transcoder
.. autoclass:: eventsourcing.msgspec.application.WithTranscoder
```

## DCB Abstractions

```{eval-rst}
.. autoclass:: eventsourcing.msgspec.CommandSlice
.. autoclass:: eventsourcing.msgspec.QuerySlice
.. autoclass:: eventsourcing.msgspec.EnduringObject
.. autoclass:: eventsourcing.msgspec.Group
.. autoclass:: eventsourcing.msgspec.DcbApplication
.. autoclass:: eventsourcing.msgspec.DcbReadModelPolicy
```

## Aggregates

```{eval-rst}
.. autoclass:: eventsourcing.msgspec.ImmutableAggregate
.. autoclass:: eventsourcing.msgspec.ImmutableAggregateSnapshot
.. autoclass:: eventsourcing.msgspec.MutableAggregateSnapshot
.. autoclass:: eventsourcing.msgspec.Aggregate
.. autoclass:: eventsourcing.msgspec.AggregateState
.. autoclass:: eventsourcing.msgspec.AggregatesApplication
.. autoclass:: eventsourcing.msgspec.AggregatesReadModelPolicy
```
