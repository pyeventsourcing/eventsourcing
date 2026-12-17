# Domains

Core abstractions for decisions, event envelopes, consistency boundaries, slices, enduring objects, and aggregates (`eventsourcing.domain`).

## Protocols and function types

```{eval-rst}
.. automodule:: eventsourcing.types
```

## Envelopes and decisions

```{eval-rst}
.. autoclass:: eventsourcing.domain.AbstractDecision
.. autoclass:: eventsourcing.domain.GenericEnvelope
.. autoclass:: eventsourcing.domain.Tagged
.. autoclass:: eventsourcing.domain.Streamed
.. autoclass:: eventsourcing.decorator.SupportsEventDecorator
```

## Decorators

```{eval-rst}
.. autofunction:: eventsourcing.decorator.event
.. autofunction:: eventsourcing.domain.projector
```

## Generic DCB perspectives

```{eval-rst}
.. autoclass:: eventsourcing.domain.Selector
.. autoclass:: eventsourcing.domain.GenericPerspective
.. autoclass:: eventsourcing.domain.GenericEnduringObject
.. autoclass:: eventsourcing.domain.GenericGroup
.. autoclass:: eventsourcing.domain.GenericCommandSlice
.. autoclass:: eventsourcing.domain.GenericQuerySlice
```

## Generic stream-based aggregates

```{eval-rst}
.. autoclass:: eventsourcing.domain.GenericAggregate
.. autoclass:: eventsourcing.domain.EventSourcedLog
.. autofunction:: eventsourcing.domain.evolve_aggregate
```

## Functional decider

```{eval-rst}
.. automodule:: eventsourcing.decider
```
