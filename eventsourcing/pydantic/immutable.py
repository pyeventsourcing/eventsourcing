from __future__ import annotations

from typing import Any, Self, override

from pydantic import BaseModel, ConfigDict

import eventsourcing.domain
from eventsourcing.domain import Streamed


class Immutable(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Decision(Immutable, eventsourcing.domain.AbstractDecision):
    @override
    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


class ImmutableAggregate(Immutable):
    id: str
    version: int


class ImmutableAggregateSnapshot(Decision):
    @classmethod
    def take(cls, aggregate: ImmutableAggregate) -> Streamed[Self]:
        aggregate_state = {
            key: getattr(aggregate, key) for key in type(aggregate).model_fields
        }
        snapshot = cls(**aggregate_state)
        return Streamed(
            decision=snapshot,
            stream_id=aggregate.id,
            stream_position=aggregate.version,
        )
