from __future__ import annotations

from copy import deepcopy
from typing import Self, override

import eventsourcing.domain
from eventsourcing.domain import Streamed
from eventsourcing.msgspec import Decision


class Aggregate(eventsourcing.domain.GenericAggregate[Decision]):
    pass


class CommandSlice(eventsourcing.domain.GenericCommandSlice[Decision]):
    pass


class QuerySlice(eventsourcing.domain.GenericQuerySlice[Decision]):
    pass


class EnduringObject(eventsourcing.domain.GenericEnduringObject[Decision]):
    pass


class Group(eventsourcing.domain.GenericGroup[Decision]):
    pass


class MutableAggregateSnapshot(Decision):
    @classmethod
    def take(cls, aggregate: Aggregate) -> Streamed[Self]:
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
