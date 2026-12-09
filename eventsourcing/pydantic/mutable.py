from __future__ import annotations

from copy import deepcopy
from typing import Self, override

import eventsourcing.domain
from eventsourcing.domain import Streamed
from eventsourcing.pydantic.immutable import Decision


class Aggregate(eventsourcing.domain.GenericAggregate[Decision]):
    """
    Pydantic-backed event-sourced aggregate.
    """


class CommandSlice(eventsourcing.domain.GenericCommandSlice[Decision]):
    """
    Pydantic-backed DCB command slice.
    """


class QuerySlice(eventsourcing.domain.GenericQuerySlice[Decision]):
    """
    Pydantic-backed DCB query slice.
    """


class EnduringObject(eventsourcing.domain.GenericEnduringObject[Decision]):
    """
    Pydantic-backed DCB enduring object.
    """


class Group(eventsourcing.domain.GenericGroup[Decision]):
    """
    Pydantic-backed DCB group spanning multiple enduring objects.
    """


class MutableAggregateSnapshot(Decision):
    """
    Pydantic-backed snapshot decision for a mutable aggregate.
    """

    @classmethod
    def take(cls, aggregate: Aggregate) -> Streamed[Self]:
        """Creates a streamed snapshot envelope from the aggregate."""
        aggregate_state = dict(aggregate.__dict__)
        aggregate_state.pop("_triggered_events")
        aggregate_id = aggregate_state.pop("id")
        aggregate_version = aggregate_state.pop("version")
        snapshot = cls(**deepcopy(aggregate_state))
        return Streamed(
            decision=snapshot,
            stream_id=aggregate_id,
            stream_position=aggregate_version,
        )

    @override
    def mutate[TState](self, obj: TState | None) -> TState | None:
        """Reconstructs the snapshotted :class:`Aggregate` object."""
        assert obj is not None
        for key in type(self).model_fields:
            object.__setattr__(obj, key, getattr(self, key))
        return obj
