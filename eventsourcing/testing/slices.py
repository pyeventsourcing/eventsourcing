from __future__ import annotations

from typing import TYPE_CHECKING, Any

from eventsourcing.domain import (
    GenericCommandSlice,
    GenericQuerySlice,
    Selector,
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
    def __init__(
        self,
        *events: Any,
    ):
        self.events = list(events)

    def when[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]](
        self, slice_: TSlice, /
    ) -> When[TSlice]:
        return When(
            given_events=self.events,
            slice_=slice_,
        )


class When[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]]:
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

        for event in self.given_events:
            assert isinstance(event, MutatorProtocol)
            event.mutate(self.slice)

        if isinstance(self.slice, GenericCommandSlice):
            self.slice.execute()
        self.collected = self.slice.collect_triggered_events()

    def then(
        self,
        *expected: Any,
    ) -> TSlice:
        assert len(self.collected) == len(
            expected
        ), f"Expected {len(expected)} events, got {len(self.collected)}"
        for i, (actual, exp) in enumerate(zip(self.collected, expected, strict=True)):
            assert actual.decision == exp.decision, (
                f"Event {i} decision mismatch: "
                f"expected {exp.decision}, got {actual.decision}"
            )
            assert (
                actual.tags == exp.tags
            ), f"Event {i} tags mismatch: expected {exp.tags}, got {actual.tags}"

        return self.slice


class WhenSlice[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]]:
    def __init__(self, slice_: TSlice):
        self.slice = slice_

    def given(
        self,
        *events: Any,
    ) -> When[TSlice]:
        return When(
            given_events=list(events),
            slice_=self.slice,
        )


def given(
    *events: Any,
) -> Given:
    return Given(*events)


def when[TSlice: GenericCommandSlice[Any] | GenericQuerySlice[Any]](
    slice_: TSlice, /
) -> WhenSlice[TSlice]:
    return WhenSlice(slice_)
