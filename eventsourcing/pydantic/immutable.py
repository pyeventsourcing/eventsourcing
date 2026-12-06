from __future__ import annotations

from typing import Any, override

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
    state: dict[str, Any]

    @classmethod
    def take(cls, aggregate: ImmutableAggregate) -> Streamed[Decision]:
        decision = cls(
            state=aggregate.model_dump(),
        )
        return Streamed(
            decision=decision,
            stream_id=aggregate.id,
            stream_position=aggregate.version,
        )
