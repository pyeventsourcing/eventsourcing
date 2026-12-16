from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from types import UnionType
from typing import TYPE_CHECKING, TypeAliasType, get_args

from eventsourcing.domain import AbstractDecision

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

    last_event_position: int | None
    """Highest sequence position among events that matched the query, or `None`."""

    count: int
    """Number of matching events folded into ``state``."""

    @property
    def exists(self) -> bool:
        """`True` if at least one matching event was folded (`count > 0`)."""
        return self.count > 0


type DecisionTypeAtom = type[AbstractDecision] | TypeAliasType | UnionType
type DecisionTypeSpec = DecisionTypeAtom | Iterable[DecisionTypeAtom]


def expand_types(
    spec: DecisionTypeSpec,
) -> tuple[type[AbstractDecision], ...]:
    """
    Expands a `~eventsourcing.domain.AbstractDecision` class, union expression,
    PEP 695 ``type`` alias, or iterable thereof into a deduplicated tuple of
    concrete decision classes suitable for `~eventsourcing.domain.Selector.types`.
    """
    if isinstance(spec, type) and issubclass(spec, AbstractDecision):
        return (spec,)
    value = getattr(spec, "__value__", spec)
    if args := get_args(value):
        return tuple(t for arg in args for t in expand_types(arg))
    if isinstance(spec, Iterable) and not isinstance(spec, (str, bytes)):
        return tuple(t for item in spec for t in expand_types(item))
    msg = f"Expected AbstractDecision subclass or union, got {spec!r}"
    raise TypeError(msg)
