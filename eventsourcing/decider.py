from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from eventsourcing.types import DeciderFunc, EvolverFunc, InitialStateFunc


@dataclass(frozen=True, kw_only=True)
class Decider[TCommand, TState, TEvent]:
    """
    Bundles the three pure functions (``initial_state``, ``evolve``, and ``decide``)
    defining a functional decider for use with
    `~eventsourcing.application.GenericDcbApplication.decide` and
    `~eventsourcing.testing.decider.DeciderSpecification`.
    """

    initial_state: InitialStateFunc[TState]
    """Zero-argument callable returning the starting state before any events exist."""

    evolve: EvolverFunc[TState, TEvent]
    """Pure state-transition function ``(state, event) -> state``."""

    decide: DeciderFunc[TCommand, TState, TEvent]
    """Command-handling function ``(command, state) -> Sequence[event]``."""


@dataclass(frozen=True)
class DecisionResult[TState, TEvent]:
    """
    Outcome returned by `~eventsourcing.application.GenericDcbApplication.decide`
    after executing a command against a `Decider`.
    """

    position: int | None
    """
    Sequence position after appending ``events``, or the read ``head`` position
    if no new events were appended.
    """

    state: TState
    """Updated state after folding ``events`` onto the projected state."""

    events: tuple[TEvent, ...]
    """Tuple of newly recorded domain decision objects emitted by ``decide``."""


@dataclass(frozen=True)
class ProjectedState[TState]:
    """
    Folded state and sequence-position metadata returned by
    `~eventsourcing.application.DcbRepository.project`.
    """

    state: TState
    """Final state produced by folding matching events with ``evolve``."""

    head: int | None
    """Highest known store sequence position covered by the read, or `None`."""

    max_seen_position: int | None
    """Highest sequence position among events that matched the query, or `None`."""

    count: int
    """Number of matching events folded into ``state``."""

    @property
    def exists(self) -> bool:
        """`True` if at least one matching event was folded (`count > 0`)."""
        return self.count > 0
