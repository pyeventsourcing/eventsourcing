# Domains

Core abstractions for decisions, event envelopes, consistency boundaries, slices, enduring objects, and aggregates (`eventsourcing.domain`).

## Protocols and function types

```{eval-rst}
.. automodule:: eventsourcing.types
```

## Envelopes and decisions

```{eval-rst}
.. autoclass:: eventsourcing.domain.GenericEnvelope

.. autoclass:: eventsourcing.domain.Tagged

.. autoclass:: eventsourcing.domain.Streamed

.. autoclass:: eventsourcing.domain.AbstractDecision
```


## Decorators

```{eval-rst}
.. autoclass:: eventsourcing.decorator.SupportsEventDecorator

.. autofunction:: eventsourcing.decorator.event
```

## Generic DCB perspectives

```{eval-rst}
.. autoclass:: eventsourcing.domain.GenericPerspective

.. autoclass:: eventsourcing.domain.GenericEnduringObject

.. autoclass:: eventsourcing.domain.GenericGroup

.. autoclass:: eventsourcing.domain.GenericCommandSlice

.. autoclass:: eventsourcing.domain.GenericQuerySlice

.. autoclass:: eventsourcing.domain.Selector
```

## Generic stream-based aggregates

```{eval-rst}
.. autoclass:: eventsourcing.domain.GenericAggregate

.. autoclass:: eventsourcing.domain.EventSourcedLog

.. autofunction:: eventsourcing.domain.projector

.. autofunction:: eventsourcing.domain.evolve_aggregate
```
