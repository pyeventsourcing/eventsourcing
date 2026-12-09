from __future__ import annotations

from abc import ABCMeta
from typing import Any, Self, TypeVar, override

import msgspec

import eventsourcing.domain
from eventsourcing.domain import Streamed

_M = TypeVar("_M", bound="ImmutableMeta")


class ImmutableMeta(msgspec.StructMeta, ABCMeta):
    def __new__(
        mcls: type[_M],
        name: str,
        bases: tuple[type, ...],
        namespace: dict[str, Any],
        /,
        **kwargs: Any,
    ) -> _M:
        kwargs.setdefault("frozen", True)
        return super().__new__(mcls, name, bases, namespace, **kwargs)


class Immutable(msgspec.Struct, metaclass=ImmutableMeta):
    pass


class Decision(Immutable, eventsourcing.domain.AbstractDecision):
    @override
    def as_dict(self) -> dict[str, Any]:
        return {key: getattr(self, key) for key in self.__struct_fields__}


class ImmutableAggregate(Immutable):
    id: str
    version: int


class ImmutableAggregateSnapshot(Decision):
    @classmethod
    def take(cls, aggregate: ImmutableAggregate) -> Streamed[Self]:
        aggregate_state = {
            key: getattr(aggregate, key) for key in aggregate.__struct_fields__
        }
        snapshot = cls(**aggregate_state)
        return Streamed(
            decision=snapshot,
            stream_id=aggregate.id,
            stream_position=aggregate.version,
        )
