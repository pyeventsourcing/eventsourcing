# Domain Modeling

Core abstractions for decisions, event envelopes, consistency boundaries, slices, enduring objects, and aggregates (`eventsourcing.domain`).

## Type Aliases and Protocols

```{eval-rst}
.. automodule:: eventsourcing.types
```

## Decisions & Envelopes

```{eval-rst}
.. autoclass:: eventsourcing.domain.Decision

.. autoclass:: eventsourcing.domain.EventEnvelope

.. autoclass:: eventsourcing.domain.TaggedEvent

.. autoclass:: eventsourcing.domain.StreamEvent
```

## Consistency Boundaries & Slices

```{eval-rst}
.. autoclass:: eventsourcing.domain.Selector

.. autoclass:: eventsourcing.domain.Perspective

.. autoclass:: eventsourcing.domain.CommandSlice

.. autoclass:: eventsourcing.domain.QuerySlice

.. autoclass:: eventsourcing.domain.EnduringObject

.. autoclass:: eventsourcing.domain.Group
```

## Classic Aggregates & Logs

```{eval-rst}
.. autoclass:: eventsourcing.domain.Aggregate

.. autoclass:: eventsourcing.domain.EventSourcedLog

.. autofunction:: eventsourcing.domain.projector

.. autofunction:: eventsourcing.domain.evolve_aggregate
```

## Decorators & Dispatch

```{eval-rst}
.. autofunction:: eventsourcing.decorator.event

.. autoclass:: eventsourcing.decorator.SupportsEventDecorator

.. autoclass:: eventsourcing.dispatch.singledispatchmethod
```

## Event Metadata Context

```{eval-rst}
.. autofunction:: eventsourcing.metadata.get_metadata_from_context

.. autofunction:: eventsourcing.metadata.put_metadata_in_context

.. autofunction:: eventsourcing.metadata.set_metadata_in_context

.. autofunction:: eventsourcing.metadata.null_metadata_in_context
```
