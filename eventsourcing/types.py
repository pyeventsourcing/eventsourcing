from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import (
    TYPE_CHECKING,
    Any,
    Protocol,
    runtime_checkable,
)

if TYPE_CHECKING:
    from uuid import UUID

    from eventsourcing.domain import Streamed


@runtime_checkable
class EnvelopeProtocol[TDecision](Protocol):
    """Structural protocol for persistence envelopes wrapping a domain decision."""

    @property
    def decision(self) -> TDecision:
        """The wrapped domain decision object."""
        ...

    @property
    def event_id(self) -> UUID:
        """Unique identifier for this recorded event."""
        ...

    @property
    def metadata(self) -> dict[str, str]:
        """Key-value metadata dictionary recorded alongside the decision."""
        ...


@runtime_checkable
class TaggedProtocol[TDecision](EnvelopeProtocol[TDecision], Protocol):
    """Structural protocol for DCB envelopes carrying consistency-boundary `tags`."""

    @property
    def tags(self) -> Sequence[str]:
        """Sequence of string tags attached to the event."""
        ...


@runtime_checkable
class StreamedProtocol[TDecision](EnvelopeProtocol[TDecision], Protocol):
    """Structural protocol for stream-based envelopes carrying stream coordinates."""

    @property
    def stream_id(self) -> str:
        """Identifier of the aggregate stream."""
        ...

    @property
    def stream_position(self) -> int:
        """1-based sequential version within the stream."""
        ...


@runtime_checkable
class CollectorProtocol[TEnvelope: EnvelopeProtocol[Any]](Protocol):
    """Protocol for objects that support collecting pending events."""

    def collect_triggered_events(self) -> Sequence[TEnvelope]:
        """Returns a sequence of events."""
        ...


@runtime_checkable
class MutableAggregateProtocol[
    TEnvelope: StreamedProtocol[Any],
](
    CollectorProtocol[TEnvelope],
    Protocol,
):
    """
    Structural protocol for mutable stream-based aggregates with `id` and `version`.
    """

    id: str
    """Unique identifier of the aggregate stream."""

    version: int
    """Current 1-based stream version of the aggregate."""


@runtime_checkable
class ImmutableAggregateProtocol(Protocol):
    """
    Structural protocol for immutable aggregate states exposing `id` and `version`.
    """

    @property
    def id(self) -> str:
        """Unique identifier of the aggregate stream."""
        ...

    @property
    def version(self) -> int:
        """Current 1-based stream version of the aggregate."""
        ...


@runtime_checkable
class MutatorProtocol(Protocol):
    """
    Structural protocol for objects (decisions or envelopes) capable of mutating state.
    """

    def mutate[TState](self, obj: TState | None) -> TState | None:
        """
        Evolves ``obj`` (or initialises state from None) and returns the updated state.
        """


@runtime_checkable
class SnapshotProtocol[TDecision](Protocol):
    """
    Structural protocol for snapshot classes capable of capturing aggregate state.
    """

    def take(
        self, obj: MutableAggregateProtocol[Any] | ImmutableAggregateProtocol
    ) -> Streamed[TDecision]:
        """
        Captures ``obj`` into a `~eventsourcing.domain.Streamed` snapshot envelope.
        """
        ...


type InitialStateFunc[TState] = Callable[[], TState]
"""Zero-argument callable returning the initial state before any events are applied."""

type EvolverFunc[TState, TEvent] = Callable[
    [TState, TEvent],
    TState,
]
"""Pure state-transition callable ``(state, event) -> state``."""

type DeciderFunc[TCommand, TState, TEvent] = Callable[
    [TCommand, TState],
    Sequence[TEvent],
]
"""Command-handling callable ``(command, state) -> Sequence[event]``."""

type ProjectorFunc[TState, TEvent] = Callable[
    [TState | None, Iterable[TEvent]],
    TState | None,
]
"""
Stream-folding callable ``(initial, events) -> state | None``
returned by `~eventsourcing.domain.projector`.
"""
