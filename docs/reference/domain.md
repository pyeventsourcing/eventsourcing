# Domain Models

Core abstractions for decisions, event envelopes, consistency boundaries, slices, enduring objects, and aggregates (`eventsourcing.domain`).

## Protocols and function types

```{eval-rst}
.. automodule:: eventsourcing.types
```

## Generic envelopes

```{eval-rst}
.. autoclass:: eventsourcing.domain.AbstractDecision

.. autoclass:: eventsourcing.domain.GenericEnvelope

.. autoclass:: eventsourcing.domain.Tagged

.. autoclass:: eventsourcing.domain.Streamed
```


## Decorators

```{eval-rst}
.. autoclass:: eventsourcing.decorator.SupportsEventDecorator

.. autofunction:: eventsourcing.decorator.event
```

## Generic perspectives

```{eval-rst}
.. autoclass:: eventsourcing.domain.Selector

.. autoclass:: eventsourcing.domain.GenericPerspective

.. autoclass:: eventsourcing.domain.GenericCommandSlice

.. autoclass:: eventsourcing.domain.GenericQuerySlice

.. autoclass:: eventsourcing.domain.GenericEnduringObject

.. autoclass:: eventsourcing.domain.GenericGroup
```

## Generic aggregates

```{eval-rst}
.. autoclass:: eventsourcing.domain.GenericAggregate

.. autoclass:: eventsourcing.domain.EventSourcedLog

.. autofunction:: eventsourcing.domain.projector

.. autofunction:: eventsourcing.domain.evolve_aggregate
```
