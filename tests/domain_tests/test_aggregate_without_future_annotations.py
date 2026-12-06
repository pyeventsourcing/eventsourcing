# This module deliberately doesn't have "from __future__ import annotations".
#
# Since Python 3.14 (PEP 649 and PEP 749), class annotations are evaluated lazily
# and are not in the class __dict__ unless the future import is used, so these
# tests check that aggregates declared with class annotations still work.

from unittest import TestCase
from uuid import UUID, uuid4

from eventsourcing.domain import Aggregate, event
from eventsourcing.utils import get_method_name


class TestAggregateWithoutFutureAnnotations(TestCase):
    def test_annotations_define_init_with_positional_arg(self) -> None:
        class Rabbit(Aggregate):
            name: str

            class Born(Aggregate.Created):
                name: str

        self.assertTrue("__dataclass_fields__" in Rabbit.__dict__)

        rabbit = Rabbit("peter")  # type: ignore[call-arg]
        self.assertEqual(rabbit.name, "peter")
        self.assertIsInstance(rabbit.pending_events[0], Rabbit.Born)

    def test_annotations_define_init_with_keyword_arg(self) -> None:
        class Shop(Aggregate):
            name: str

            @event("NameUpdated")
            def update_name(self, name: str) -> None:
                self.name = name

        shop = Shop(name="Cool Cafe")  # type: ignore[call-arg]
        self.assertEqual(shop.name, "Cool Cafe")

        shop.update_name("Busy Bar")
        self.assertEqual(shop.name, "Busy Bar")

        pending_events = shop.collect_events()
        self.assertEqual(len(pending_events), 2)
        self.assertEqual(pending_events[0].name, "Cool Cafe")  # type: ignore[attr-defined]
        self.assertIsInstance(pending_events[1], Shop.NameUpdated)  # type: ignore[attr-defined]

        # Reconstruct from the events.
        copy = None
        for e in pending_events:
            copy = e.mutate(copy)
        assert isinstance(copy, Shop)
        self.assertEqual(copy.name, "Busy Bar")

    def test_annotations_with_created_event_name(self) -> None:
        class Rabbit(Aggregate, created_event_name="Born"):
            name: str

        rabbit = Rabbit("peter")  # type: ignore[call-arg]
        self.assertEqual(rabbit.name, "peter")
        self.assertIsInstance(rabbit.pending_events[0], Rabbit.Born)  # type: ignore[attr-defined]

    def test_annotations_mention_id(self) -> None:
        class Account(Aggregate):
            id: UUID  # pyright: ignore [reportIncompatibleMethodOverride]
            number: str

        with self.assertRaises(TypeError) as cm:
            Account()
        self.assertEqual(
            cm.exception.args[0],
            f"{get_method_name(Account.__init__)}() missing 2 "
            "required positional arguments: 'id' and 'number'",
        )

        account_id = uuid4()
        account = Account(id=account_id, number="1")  # type: ignore[call-arg]
        self.assertEqual(account.id, account_id)
        self.assertEqual(account.number, "1")
        self.assertNotIn("id", Account.__dataclass_fields__)  # type: ignore[attr-defined]

    def test_event_class_declared_with_annotations(self) -> None:
        class Dog(Aggregate):
            def __init__(self) -> None:
                self.tricks: list[str] = []

            class TrickAdded(Aggregate.Event):
                trick: str

            @event(TrickAdded)
            def add_trick(self, trick: str) -> None:
                self.tricks.append(trick)

        dog = Dog()
        dog.add_trick("roll over")
        self.assertEqual(dog.tricks, ["roll over"])

        pending_events = dog.collect_events()
        self.assertIsInstance(pending_events[1], Dog.TrickAdded)
        self.assertEqual(pending_events[1].trick, "roll over")  # type: ignore[attr-defined]

        # Reconstruct from the events.
        copy = None
        for e in pending_events:
            copy = e.mutate(copy)
        assert isinstance(copy, Dog)
        self.assertEqual(copy.tricks, ["roll over"])

    def test_subclass_without_annotations(self) -> None:
        class Base(Aggregate):
            name: str

        class Sub(Base):
            pass

        with self.assertRaises(TypeError):
            Sub()

        sub = Sub(name="a")  # type: ignore[call-arg]
        self.assertEqual(sub.name, "a")

    def test_no_annotations_no_dataclass(self) -> None:
        class MyAggregate(Aggregate):
            pass

        self.assertFalse("__dataclass_fields__" in MyAggregate.__dict__)
