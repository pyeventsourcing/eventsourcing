# Pydantic

The `eventsourcing.msgspec` module implements modeling with [Pydantic](https://pydantic.dev/docs/validation/latest/get-started/).

## Events

```{eval-rst}
.. autoclass:: eventsourcing.pydantic.Immutable
.. autoclass:: eventsourcing.pydantic.Decision
.. autoclass:: eventsourcing.pydantic.Transcoder
.. autoclass:: eventsourcing.pydantic.application.WithTranscoder
```

## DCB abstractions

```{eval-rst}
.. autoclass:: eventsourcing.pydantic.CommandSlice
.. autoclass:: eventsourcing.pydantic.QuerySlice
.. autoclass:: eventsourcing.pydantic.EnduringObject
.. autoclass:: eventsourcing.pydantic.Group
.. autoclass:: eventsourcing.pydantic.DcbApplication
.. autoclass:: eventsourcing.pydantic.DcbReadModelPolicy
```

## Aggregates

```{eval-rst}
.. autoclass:: eventsourcing.pydantic.ImmutableAggregate
.. autoclass:: eventsourcing.pydantic.ImmutableAggregateSnapshot
.. autoclass:: eventsourcing.pydantic.MutableAggregateSnapshot
.. autoclass:: eventsourcing.pydantic.Aggregate
.. autoclass:: eventsourcing.pydantic.AggregateState
.. autoclass:: eventsourcing.pydantic.AggregatesApplication
.. autoclass:: eventsourcing.pydantic.AggregatesReadModelPolicy
```
