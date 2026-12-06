from __future__ import annotations

import typing
from typing import Any, override

import eventsourcing.domain
from eventsourcing.domain import Streamed
from eventsourcing.msgspec import Decision
from eventsourcing.msgspec.immutable import Immutable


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


class AggregateState(Immutable):
    pass


class MutableAggregateSnapshot(Decision):
    state: Any

    @classmethod
    def take(cls, aggregate: Aggregate) -> Streamed[Decision]:
        type_of_snapshot_state = typing.get_type_hints(cls)["state"]
        aggregate_state = dict(aggregate.__dict__)
        aggregate_state.pop("new_envelopes")
        aggregate_id = aggregate_state.pop("id")
        aggregate_version = aggregate_state.pop("version")
        snapshot_state = type_of_snapshot_state(**aggregate_state)
        return Streamed(
            decision=cls(state=snapshot_state),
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
