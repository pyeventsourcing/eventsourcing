from typing import override
from unittest import TestCase

from eventsourcing.dataclasses import CommandSlice, Decision, QuerySlice
from eventsourcing.decorator import triggers
from eventsourcing.domain import Selector, Tagged
from eventsourcing.errors import ProgrammingError
from eventsourcing.testing.slices import given, when


class TestGivenWhenThen(TestCase):
    def test_gwt_flow(self) -> None:
        class MyDecision(Decision):
            pass

        class MySlice(CommandSlice):
            def __init__(self, obj_id: str):
                self.obj_id = obj_id
                self.executed = False

            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision], tags=[self.obj_id])

            @override
            def execute(self) -> None:
                self.trigger_event(MyDecision)
                self.executed = True

        # 1. Given an event that matches the boundary
        obj_id = "123"
        event = Tagged(decision=MyDecision(), tags=[obj_id])

        # 2. When we execute a slice
        slice_ = MySlice(obj_id=obj_id)
        when = given(event).when(slice_)

        # 3. Then we should see the expected results
        # Test .then() assertion with TaggedEvent
        expected_event = Tagged(decision=MyDecision(), tags=[])
        when.then(expected_event)

        # The execute method should have been called automatically
        self.assertTrue(slice_.executed)

    def test_boundary_mismatch_raises_assertion_error(self) -> None:
        class MyDecision(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision], tags=["123"])

            @override
            def execute(self) -> None:
                pass

        # Event with different tag
        event = Tagged(decision=MyDecision(), tags=["456"])

        slice_ = MySlice()

        with self.assertRaises(AssertionError) as cm:
            given(event).when(slice_)
        self.assertIn("Consistency boundary wouldn't have selected", str(cm.exception))

    def test_then_assertion_failure(self) -> None:
        class MyDecision(Decision):
            pass

        class OtherDecision(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision])

            @override
            def execute(self) -> None:
                self.trigger_event(MyDecision)

        when = given(Tagged(decision=MyDecision(), tags=[])).when(MySlice())

        with self.assertRaises(AssertionError):
            when.then(Tagged(decision=OtherDecision(), tags=[]))

    def test_multiple_events(self) -> None:
        class MyDecision(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision])

            @override
            def execute(self) -> None:
                self.trigger_event(MyDecision)
                self.trigger_event(MyDecision)

        event = Tagged(decision=MyDecision(), tags=[])
        when = given(event).when(MySlice())

        when.then(
            Tagged(decision=MyDecision(), tags=[]),
            Tagged(decision=MyDecision(), tags=[]),
        )

    def test_multiple_selectors_in_boundary(self) -> None:
        class Decision1(Decision):
            pass

        class Decision2(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> list[Selector]:
                return [Selector(types=[Decision1]), Selector(types=[Decision2])]

            @override
            def execute(self) -> None:
                pass

        # Matches first selector
        event1 = Tagged(decision=Decision1(), tags=[])
        given(event1).when(MySlice()).then()

        # Matches second selector
        event2 = Tagged(decision=Decision2(), tags=[])
        given(event2).when(MySlice()).then()

        # Matches neither
        class Decision3(Decision):
            pass

        event3 = Tagged(decision=Decision3(), tags=[])
        with self.assertRaises(AssertionError):
            given(event3).when(MySlice())

    def test_selector_matches_all_if_empty(self) -> None:
        class MyDecision(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                # Empty selector matches everything
                return Selector()

            @override
            def execute(self) -> None:
                pass

        event = Tagged(decision=MyDecision(), tags=["any"])
        given(event).when(MySlice()).then()

    def test_slice_projection_command(self) -> None:
        class MyDecision(Decision):
            obj_id: str
            value: int

        class MySlice(CommandSlice):
            def __init__(self, obj_id: str):
                self.obj_id = obj_id
                self.total = 0

            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision], tags=[self.obj_id])

            @triggers(MyDecision)
            def apply_decision(self, value: int) -> None:
                self.total += value

            @override
            def execute(self) -> None:
                if self.total > 10:
                    self.trigger_event(MyDecision, obj_id=self.obj_id, value=100)

        obj_id = "123"
        event1 = Tagged(decision=MyDecision(obj_id=obj_id, value=5), tags=[obj_id])
        event2 = Tagged(decision=MyDecision(obj_id=obj_id, value=6), tags=[obj_id])

        # total = 5 + 6 = 11 > 10, so it should trigger another event
        when = given(event1, event2).when(MySlice(obj_id=obj_id))

        when.then(Tagged(decision=MyDecision(obj_id=obj_id, value=100), tags=[]))

    def test_slice_projection_query(self) -> None:
        class MyDecision(Decision):
            obj_id: str
            value: int

        class MySlice(QuerySlice):
            def __init__(self, obj_id: str):
                self.obj_id = obj_id
                self.total = 0

            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision], tags=[self.obj_id])

            @triggers(MyDecision)
            def apply_decision(self, value: int) -> None:
                self.total += value

        obj_id = "123"
        event1 = Tagged(decision=MyDecision(obj_id=obj_id, value=5), tags=[obj_id])
        event2 = Tagged(decision=MyDecision(obj_id=obj_id, value=6), tags=[obj_id])

        # total = 5 + 6 = 11 > 10, so it should trigger another event
        my_slice = MySlice(obj_id=obj_id)
        given(event1, event2).when(my_slice).then()
        self.assertEqual(11, my_slice.total)

    def test_then_assertion_failures(self) -> None:
        class MyDecision(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector()

            @override
            def execute(self) -> None:
                self.trigger_event(MyDecision, ["tag1"])

        # Length mismatch
        with self.assertRaises(AssertionError) as cm:
            given(Tagged(decision=MyDecision(), tags=[])).when(MySlice()).then()
        self.assertIn("Expected 0 events, got 1", str(cm.exception))

        # Decision mismatch
        class OtherDecision(Decision):
            pass

        with self.assertRaises(AssertionError) as cm:
            given(Tagged(decision=MyDecision(), tags=[])).when(MySlice()).then(
                Tagged(decision=OtherDecision(), tags=["tag1"])
            )
        self.assertIn("decision mismatch", str(cm.exception))

        # Tags mismatch
        with self.assertRaises(AssertionError) as cm:
            given(Tagged(decision=MyDecision(), tags=[])).when(MySlice()).then(
                Tagged(decision=MyDecision(), tags=["tag2"])
            )
        self.assertIn("tags mismatch", str(cm.exception))

    def test_then_raises(self) -> None:
        class DomainError(Exception):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector()

            @override
            def execute(self) -> None:
                msg = "not allowed"
                raise DomainError(msg)

        # Expected exception without match
        given().when(MySlice()).then_raises(DomainError)

        # Expected exception with matching regex
        given().when(MySlice()).then_raises(DomainError, match=r"not \w+")

        # Non-matching regex fails with AssertionError
        with self.assertRaises(AssertionError) as cm:
            given().when(MySlice()).then_raises(DomainError, match="other")
        self.assertIn("did not match", str(cm.exception))

        # Unexpected exception type propagates
        with self.assertRaises(DomainError):
            given().when(MySlice()).then_raises(ValueError)

    def test_then_raises_fails_when_nothing_raised(self) -> None:
        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector()

            @override
            def execute(self) -> None:
                pass

        with self.assertRaises(AssertionError) as cm:
            given().when(MySlice()).then_raises(ValueError)
        self.assertIn("Expected ValueError to be raised", str(cm.exception))

    def test_running_slice_twice_raises_programming_error(self) -> None:
        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector()

            @override
            def execute(self) -> None:
                pass

        slice_ = MySlice()
        given().when(slice_).then()

        with self.assertRaises(ProgrammingError) as cm:
            given().when(slice_).then()

        self.assertIn("MySlice instance has already been executed", str(cm.exception))


class TestWhenGivenThen(TestCase):
    def test_when_given_then_flow(self) -> None:
        class MyDecision(Decision):
            pass

        class MySlice(CommandSlice):
            def __init__(self, obj_id: str):
                self.obj_id = obj_id
                self.executed = False

            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision], tags=[self.obj_id])

            @override
            def execute(self) -> None:
                self.trigger_event(MyDecision)
                self.executed = True

        obj_id = "123"
        event = Tagged(decision=MyDecision(), tags=[obj_id])

        slice_ = MySlice(obj_id=obj_id)
        result = when(slice_).given(event)

        result.then(Tagged(decision=MyDecision(), tags=[]))
        self.assertTrue(slice_.executed)

    def test_when_given_no_events(self) -> None:
        class MyDecision(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision])

            @override
            def execute(self) -> None:
                pass

        result = when(MySlice()).given()
        result.then()

    def test_when_given_boundary_mismatch(self) -> None:
        class MyDecision(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision], tags=["123"])

            @override
            def execute(self) -> None:
                pass

        event = Tagged(decision=MyDecision(), tags=["456"])

        with self.assertRaises(AssertionError) as cm:
            when(MySlice()).given(event)
        self.assertIn("Consistency boundary wouldn't have selected", str(cm.exception))

    def test_when_given_then_with_projection(self) -> None:
        class MyDecision(Decision):
            obj_id: str
            value: int

        class MySlice(CommandSlice):
            def __init__(self, obj_id: str):
                self.obj_id = obj_id
                self.total = 0

            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision], tags=[self.obj_id])

            @triggers(MyDecision)
            def apply_decision(self, value: int) -> None:
                self.total += value

            @override
            def execute(self) -> None:
                if self.total > 10:
                    self.trigger_event(MyDecision, obj_id=self.obj_id, value=100)

        obj_id = "123"
        event1 = Tagged(decision=MyDecision(obj_id=obj_id, value=5), tags=[obj_id])
        event2 = Tagged(decision=MyDecision(obj_id=obj_id, value=6), tags=[obj_id])

        result = when(MySlice(obj_id=obj_id)).given(event1, event2)
        result.then(Tagged(decision=MyDecision(obj_id=obj_id, value=100), tags=[]))

    def test_when_given_then_assertion_failure(self) -> None:
        class MyDecision(Decision):
            pass

        class OtherDecision(Decision):
            pass

        class MySlice(CommandSlice):
            @override
            def consistency_boundary(self) -> Selector:
                return Selector(types=[MyDecision])

            @override
            def execute(self) -> None:
                self.trigger_event(MyDecision)

        result = when(MySlice()).given(Tagged(decision=MyDecision(), tags=[]))

        with self.assertRaises(AssertionError):
            result.then(Tagged(decision=OtherDecision(), tags=[]))
