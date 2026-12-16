from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

    from eventsourcing.decider import Decider


class DeciderSpecification[TCommand, TState, TEvent]:
    """Minimal Given-When-Then harness for pure functional deciders."""

    def __init__(
        self,
        decider: Decider[TCommand, TState, TEvent],
    ) -> None:
        self.decider = decider

    def given(self, *events: TEvent) -> Given[TCommand, TState, TEvent]:
        """
        Specifies events that evolve the initial state.
        """
        return Given(self, events)


class Given[TCommand, TState, TEvent]:
    """Builder holding historical events for a DeciderSpecification."""

    def __init__(
        self,
        spec: DeciderSpecification[TCommand, TState, TEvent],
        events: Sequence[TEvent],
    ) -> None:
        self._spec = spec
        self._events = events

    def when(self, command: TCommand) -> When[TCommand, TState, TEvent]:
        """Supplies ``command`` and returns an executable `When` specification."""
        return When(self._spec, self._events, command)


class When[TCommand, TState, TEvent]:
    """Executable Given-When-Then specification for a pure functional decider."""

    def __init__(
        self,
        spec: DeciderSpecification[TCommand, TState, TEvent],
        events: Sequence[TEvent],
        command: TCommand,
    ) -> None:
        self._spec = spec
        self._events = events
        self._command = command

    def _run(self) -> Sequence[TEvent]:
        state = self._spec.decider.initial_state()
        for event in self._events:
            state = self._spec.decider.evolve(state, event)
        return self._spec.decider.decide(self._command, state)

    def then(self, *expected: TEvent) -> None:
        """
        Folds historical events, invokes ``decide``, and
        asserts the returned events equal ``expected``.
        """
        actual = list(self._run())
        assert actual == list(expected), f"Expected {list(expected)!r}, got {actual!r}"

    def then_raises(
        self,
        exc_type: type[Exception],
        *,
        match: str | None = None,
    ) -> None:
        """
        Folds historical events, invokes ``decide``, and asserts
        ``exc_type`` is raised (optionally matching regex ``match``).
        """
        try:
            self._run()
        except exc_type as e:
            if match is not None and not re.search(match, str(e)):
                msg = f"Regex pattern {match!r} did not match {str(e)!r}"
                raise AssertionError(msg) from None
        else:
            msg = f"Expected {exc_type.__name__} to be raised"
            raise AssertionError(msg)
