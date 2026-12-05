# Domain Modeling

Core abstractions for decisions, event envelopes, consistency boundaries, slices, enduring objects, and aggregates (`eventsourcing.domain`).

## Types and Protocols

```{eval-rst}
.. automodule:: eventsourcing.types
```

## Envelopes and Decisions

```{eval-rst}
.. autoclass:: eventsourcing.domain.Decision

.. autoclass:: eventsourcing.domain.Envelope

.. autoclass:: eventsourcing.domain.Tagged

.. autoclass:: eventsourcing.domain.Streamed
```

```{eval-rst}
.. automodule:: eventsourcing.common
```

## Perspectives

```{eval-rst}
.. autoclass:: eventsourcing.domain.Selector

.. autoclass:: eventsourcing.domain.Perspective

.. autoclass:: eventsourcing.domain.CommandSlice

.. autoclass:: eventsourcing.domain.QuerySlice

.. autoclass:: eventsourcing.domain.EnduringObject

.. autoclass:: eventsourcing.domain.Group
```

## Aggregates

```{eval-rst}
.. autoclass:: eventsourcing.domain.Aggregate

.. autoclass:: eventsourcing.domain.EventSourcedLog

.. autofunction:: eventsourcing.domain.projector

.. autofunction:: eventsourcing.domain.evolve_aggregate
```

## Decorators

```{eval-rst}
.. autofunction:: eventsourcing.decorator.event

.. autoclass:: eventsourcing.decorator.SupportsEventDecorator
```

## Event Metadata Context

```{eval-rst}
.. autofunction:: eventsourcing.metadata.get_metadata_from_context

.. autofunction:: eventsourcing.metadata.put_metadata_in_context

.. autofunction:: eventsourcing.metadata.set_metadata_in_context

.. autofunction:: eventsourcing.metadata.null_metadata_in_context
```
