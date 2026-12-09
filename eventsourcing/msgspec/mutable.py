from __future__ import annotations

from copy import deepcopy
from typing import Self, override

import eventsourcing.domain
from eventsourcing.domain import Streamed
from eventsourcing.msgspec import Decision


class Aggregate(eventsourcing.domain.GenericAggregate[Decision]):
    """
    Msgspec-backed event-sourced aggregate.
    """


class CommandSlice(eventsourcing.domain.GenericCommandSlice[Decision]):
    """
    Msgspec-backed DCB command slice.
    """


class QuerySlice(eventsourcing.domain.GenericQuerySlice[Decision]):
    """
    Msgspec-backed DCB query slice.
    """


class EnduringObject(eventsourcing.domain.GenericEnduringObject[Decision]):
    """
    Msgspec-backed DCB enduring object.
    """


class Group(eventsourcing.domain.GenericGroup[Decision]):
    """
    Msgspec-backed DCB group spanning multiple enduring objects.
    """


class MutableAggregateSnapshot(Decision):
    """
    Msgspec-backed snapshot decision for a mutable aggregate.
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
        for key in type(self).__struct_fields__:
            object.__setattr__(obj, key, getattr(self, key))
        return obj
