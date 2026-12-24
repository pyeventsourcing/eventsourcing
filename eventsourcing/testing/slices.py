from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from eventsourcing.domain import (
    GenericCommandSlice,
    GenericQuerySlice,
    Selector,
    mark_slice_executed,
)
from eventsourcing.types import (
    MutatorProtocol,
    TaggedProtocol,
)

if TYPE_CHECKING:
    from collections.abc import Sequence


def _selector_matches[TDecision](
    selector: Selector,
    event: TaggedProtocol[TDecision],
) -> bool:
    """
    Implements DCB selection semantics for a single Selector.

    - Types are ORed.
    - Tags are ANDed.
    """

    type_matches = not selector.types or type(event.decision) in selector.types

    tag_matches = not selector.tags or set(selector.tags).issubset(event.tags)

    return type_matches and tag_matches


def _boundary_matches[TDecision](
    boundary: Selector | Sequence[Selector],
    event: TaggedProtocol[TDecision],
) -> bool:
    """
    Implements DCB selection semantics for a consistency boundary.

    Multiple selectors are ORed.
    """

    selectors = [boundary] if isinstance(boundary, Selector) else boundary

    return any(_selector_matches(selector, event) for selector in selectors)


class Given:
    """
    Builder holding historical `~eventsourcing.domain.Tagged` events
    for a slice specification.
    """

    def __init__(
        self,
        *events: Any,
    ):
        self.events = list(events)

    def when[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]](
        self, slice_: TSlice, /
    ) -> When[TSlice]:
        """
        Binds ``slice_`` against the given historical events and validates
        its consistency boundary.
        """
        return When(
            given_events=self.events,
            slice_=slice_,
        )


class When[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]]:
    """Executable Given-When-Then specification for a command or query slice."""

    def __init__(
        self,
        given_events: Sequence[Any],
        slice_: TSlice,
    ):
        self.given_events = list(given_events)
        self.slice = slice_
        boundary = self.slice.consistency_boundary()

        for event in self.given_events:
            if not _boundary_matches(boundary, event):
                msg = f"Consistency boundary wouldn't have selected: {event}"
                raise AssertionError(msg)

    def _run(self) -> Sequence[Any]:
        mark_slice_executed(self.slice)
        for event in self.given_events:
            assert isinstance(event, MutatorProtocol)
            event.mutate(self.slice)

        if isinstance(self.slice, GenericCommandSlice):
            self.slice.execute()

        return self.slice.collect_triggered_events()

    def then(self, *expected: Any) -> TSlice:
        """
        Runs the slice, asserts that triggered events match
        ``expected`` (decisions and tags), and returns the slice.
        """
        collected = self._run()
        assert len(collected) == len(
            expected
        ), f"Expected {len(expected)} events, got {len(collected)}"
        for i, (actual, exp) in enumerate(zip(collected, expected, strict=True)):
            assert actual.decision == exp.decision, (
                f"Event {i} decision mismatch: "
                f"expected {exp.decision}, got {actual.decision}"
            )
            assert (
                actual.tags == exp.tags
            ), f"Event {i} tags mismatch: expected {exp.tags}, got {actual.tags}"

        return self.slice

    def then_raises(
        self,
        exc_type: type[Exception],
        *,
        match: str | None = None,
    ) -> None:
        """
        Runs the slice and asserts that ``exc_type`` is
        raised (optionally matching regex ``match``).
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


class WhenSlice[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]]:
    """
    Builder starting a slice specification with the
    slice before supplying historical events.
    """

    def __init__(self, slice_: TSlice):
        self.slice = slice_

    def given(
        self,
        *events: Any,
    ) -> When[TSlice]:
        """
        Supplies historical `~eventsourcing.domain.Tagged` events
        and returns an executable `When` specification.
        """
        return When(
            given_events=list(events),
            slice_=self.slice,
        )

    # TODO: Cover this convenience method with a test.
    def then(self, *expected: Any) -> TSlice:
        """
        Runs the slice, asserts that triggered events match
        ``expected`` (decisions and tags), and returns the slice.
        """
        return self.given().then(*expected)

    # TODO: Cover this convenience method with a test.
    def then_raises(
        self,
        exc_type: type[Exception],
        *,
        match: str | None = None,
    ) -> None:
        """
        Runs the slice and asserts that ``exc_type`` is
        raised (optionally matching regex ``match``).
        """
        return self.given().then_raises(exc_type, match=match)


def given(
    *events: Any,
) -> Given:
    """
    Starts a Given-When-Then specification for a command or query slice with the
    given historical :class:`~eventsourcing.domain.Tagged` events.

    Chain with ``.when(slice_).then(*expected)`` or
    ``.when(slice_).then_raises(ExcType, match=...)``.
    """
    return Given(*events)


def when[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]](
    slice_: TSlice, /
) -> WhenSlice[TSlice]:
    """
    Starts a When-Given-Then specification for the given command or query slice.

    Chain with ``.given(*events).then(*expected)`` or
    ``.given(*events).then_raises(ExcType, match=...)``.
    """
    return WhenSlice(slice_)
