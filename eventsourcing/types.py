from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from uuid import UUID

    from eventsourcing.domain import Streamed

type Evolver[TState, TEvent] = Callable[
    [TState | None, TEvent],
    TState | None,
]

type Projector[TState, TEvent] = Callable[
    [TState | None, Iterable[TEvent]],
    TState | None,
]


@runtime_checkable
class EnvelopeProtocol[TDecision](Protocol):
    @property
    def decision(self) -> TDecision: ...
    @property
    def event_id(self) -> UUID: ...
    @property
    def metadata(self) -> dict[str, str]: ...


@runtime_checkable
class TaggedProtocol[TDecision](EnvelopeProtocol[TDecision], Protocol):
    @property
    def tags(self) -> list[str]: ...


@runtime_checkable
class StreamedProtocol[TDecision](EnvelopeProtocol[TDecision], Protocol):
    @property
    def stream_id(self) -> str: ...
    @property
    def stream_position(self) -> int: ...


@runtime_checkable
class SelectorProtocol[TDecision](Protocol):
    types: Sequence[type[TDecision]] = ()
    tags: Sequence[str] = ()


@runtime_checkable
class CollectorProtocol[TEnvelope: EnvelopeProtocol[Any]](Protocol):
    """Protocol for objects that support collecting pending events."""

    def collect_new_envelopes(self) -> Sequence[TEnvelope]:
        """Returns a sequence of events."""
        raise NotImplementedError  # pragma: no cover


@runtime_checkable
class PerspectiveProtocol[
    TEnvelope: TaggedProtocol[Any],
    TDecision,
](
    CollectorProtocol[TEnvelope],
    Protocol,
):
    last_known_position: int | None

    def consistency_boundary(
        self,
    ) -> SelectorProtocol[TDecision] | Sequence[SelectorProtocol[TDecision]]: ...


@runtime_checkable
class MutableAggregateProtocol[
    TEnvelope: StreamedProtocol[Any],
](
    CollectorProtocol[TEnvelope],
    Protocol,
):
    id: str
    version: int


@runtime_checkable
class ImmutableAggregateProtocol(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def version(self) -> int: ...


@runtime_checkable
class StateMutatorProtocol(Protocol):
    def mutate[TState](self, obj: TState | None) -> TState | None: ...



@runtime_checkable
class SnapshotProtocol[TDecision](Protocol):
    def take(
        self, obj: MutableAggregateProtocol[Any] | ImmutableAggregateProtocol
    ) -> Streamed[TDecision]: ...
