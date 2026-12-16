from __future__ import annotations

from typing import override
from unittest import TestCase

from eventsourcing.dataclasses import Decision, Immutable
from eventsourcing.decider import Decider
from eventsourcing.testing.decider import DeciderSpecification


class CounterError(Exception):
    pass


class Incremented(Decision):
    amount: int


class Decremented(Decision):
    amount: int


class Increment(Immutable):
    amount: int


class Decrement(Immutable):
    amount: int


class NoOp(Immutable):
    pass


type CounterEvent = Incremented | Decremented
type CounterCommand = Increment | Decrement | NoOp


def initial_state() -> int:
    return 0


def evolve(state: int, event: CounterEvent) -> int:
    match event:
        case Incremented(amount=amount):
            return state + amount
        case Decremented(amount=amount):
            return state - amount


def decide(command: CounterCommand, state: int) -> list[CounterEvent]:
    match command:
        case Increment(amount=amount):
            if amount <= 0:
                msg = "Amount must be positive"
                raise ValueError(msg)
            return [Incremented(amount=amount)]
        case Decrement(amount=amount):
            if state - amount < 0:
                msg = "Counter cannot go below zero"
                raise CounterError(msg)
            return [Decremented(amount=amount)]
        case NoOp():
            return []


example_decider = Decider(
    initial_state=initial_state,
    evolve=evolve,
    decide=decide,
)


class TestDeciderSpecification(TestCase):
    @override
    def setUp(self) -> None:
        self.spec = DeciderSpecification(example_decider)

    def test_given_no_events_then_expected_event(self) -> None:
        self.spec.given().when(Increment(amount=3)).then(Incremented(amount=3))

    def test_given_multiple_events_evolves_state(self) -> None:
        self.spec.given(
            Incremented(amount=5),
            Decremented(amount=2),
        ).when(Decrement(amount=3)).then(Decremented(amount=3))

    def test_then_no_events(self) -> None:
        self.spec.given(Incremented(amount=1)).when(NoOp()).then()

    def test_then_assertion_failure(self) -> None:
        with self.assertRaises(AssertionError) as cm:
            self.spec.given().when(Increment(amount=3)).then(Incremented(amount=99))
        self.assertIn("Expected", str(cm.exception))

    def test_then_raises_expected_exception(self) -> None:
        self.spec.given(Incremented(amount=1)).when(Decrement(amount=2)).then_raises(
            CounterError
        )

    def test_then_raises_fails_when_no_exception_raised(self) -> None:
        with self.assertRaises(AssertionError) as cm:
            self.spec.given(Incremented(amount=5)).when(
                Decrement(amount=2)
            ).then_raises(CounterError)
        self.assertIn("Expected CounterError to be raised", str(cm.exception))

    def test_then_raises_propagates_unexpected_exception(self) -> None:
        with self.assertRaises(ValueError):
            self.spec.given().when(Increment(amount=-1)).then_raises(CounterError)
