# Domain Modeling

Core abstractions for decisions, event envelopes, consistency boundaries, slices, enduring objects, and aggregates (`eventsourcing.domain`).

## Protocols and Function Types

```{eval-rst}
.. automodule:: eventsourcing.types
```

## Generic Envelopes

```{eval-rst}
.. autoclass:: eventsourcing.domain.AbstractDecision

.. autoclass:: eventsourcing.domain.GenericEnvelope

.. autoclass:: eventsourcing.domain.Tagged

.. autoclass:: eventsourcing.domain.Streamed
```

```{eval-rst}
.. automodule:: eventsourcing.common
```

## Generic Perspectives

```{eval-rst}
.. autoclass:: eventsourcing.domain.GenericSelector

.. autoclass:: eventsourcing.domain.GenericPerspective

.. autoclass:: eventsourcing.domain.GenericCommandSlice

.. autoclass:: eventsourcing.domain.GenericQuerySlice

.. autoclass:: eventsourcing.domain.GenericEnduringObject

.. autoclass:: eventsourcing.domain.GenericGroup
```

## Generic Aggregates

```{eval-rst}
.. autoclass:: eventsourcing.domain.GenericAggregate

.. autoclass:: eventsourcing.domain.EventSourcedLog

.. autofunction:: eventsourcing.domain.projector

.. autofunction:: eventsourcing.domain.evolve_aggregate
```

## Decorators

```{eval-rst}
.. autofunction:: eventsourcing.decorator.event

.. autoclass:: eventsourcing.decorator.SupportsEventDecorator
```

## Metadata Utilities

```{eval-rst}
.. autofunction:: eventsourcing.metadata.get_metadata_from_context

.. autofunction:: eventsourcing.metadata.put_metadata_in_context

.. autofunction:: eventsourcing.metadata.set_metadata_in_context

.. autofunction:: eventsourcing.metadata.null_metadata_in_context
```
