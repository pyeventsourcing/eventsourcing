from __future__ import annotations

from typing import Any, Self, override

from pydantic import BaseModel, ConfigDict

import eventsourcing.domain
from eventsourcing.domain import Streamed


class Immutable(BaseModel):
    """
    Pydantic-backed immutable value object.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)


class Decision(Immutable, eventsourcing.domain.AbstractDecision):
    """
    Pydantic domain decision object.
    """

    @override
    def as_dict(self) -> dict[str, Any]:
        """Returns the decision fields as a dictionary."""
        return self.__dict__.copy()


class ImmutableAggregate(Immutable):
    """
    Pydantic-backed immutable aggregate state with ``id`` and ``version``.
    """

    id: str
    version: int


class ImmutableAggregateSnapshot(Decision):
    """
    Pydantic-backed snapshot decision for an immutable aggregate.
    """

    @classmethod
    def take(cls, aggregate: ImmutableAggregate) -> Streamed[Self]:
        """Creates a streamed snapshot envelope from the aggregate."""
        aggregate_state = {
            key: getattr(aggregate, key) for key in type(aggregate).model_fields
        }
        snapshot = cls(**aggregate_state)
        return Streamed(
            decision=snapshot,
            stream_id=aggregate.id,
            stream_position=aggregate.version,
        )
