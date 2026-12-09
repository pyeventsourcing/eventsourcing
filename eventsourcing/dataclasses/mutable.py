from __future__ import annotations

import dataclasses
from copy import deepcopy
from typing import Self, override

from eventsourcing import domain
from eventsourcing.dataclasses.immutable import Decision
from eventsourcing.domain import Streamed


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
        for field in dataclasses.fields(type(self)):
            object.__setattr__(obj, field.name, getattr(self, field.name))
        return obj


class Aggregate(domain.GenericAggregate[Decision]):
    pass


class CommandSlice(domain.GenericCommandSlice[Decision]):
    pass


class QuerySlice(domain.GenericQuerySlice[Decision]):
    pass


class EnduringObject(domain.GenericEnduringObject[Decision]):
    pass


class Group(domain.GenericGroup[Decision]):
    pass
