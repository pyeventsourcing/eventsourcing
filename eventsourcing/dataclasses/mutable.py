from __future__ import annotations

from typing import Any, get_type_hints, override

from eventsourcing import domain
from eventsourcing.dataclasses.immutable import (
    Decision,
    Immutable,
)
from eventsourcing.domain import Streamed


class MutableAggregateSnapshot(Decision):
    state: Any

    @classmethod
    def take(cls, aggregate: Aggregate) -> Streamed[Decision]:
        type_of_snapshot_state = get_type_hints(cls)["state"]
        aggregate_state = dict(aggregate.__dict__)
        aggregate_state.pop("new_envelopes")
        aggregate_id = aggregate_state.pop("id")
        aggregate_version = aggregate_state.pop("version")
        snapshot_state = type_of_snapshot_state(**aggregate_state)
        decision = cls(state=snapshot_state)
        return Streamed(
            decision=decision,
            stream_id=aggregate_id,
            stream_position=aggregate_version,
        )

    @override
    def mutate[TState](self, obj: TState | None) -> TState | None:
        """Reconstructs the snapshotted :class:`Aggregate` object."""
        assert obj is not None
        for key in type(self.state).__struct_fields__:
            object.__setattr__(obj, key, getattr(self.state, key))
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


class AggregateState(Immutable):
    pass
