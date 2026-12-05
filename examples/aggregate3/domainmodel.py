from __future__ import annotations

from typing import override

from eventsourcing.pydantic import Aggregate, Decision


class Dog(Aggregate):
    class Event(Decision):
        @override
        def apply(self, obj: Dog) -> None:
            obj.apply(self)

    class Registered(Event):
        name: str

    class TrickAdded(Event):
        trick: str

    def __init__(self) -> None:
        self.name: str = ""
        self.tricks: list[str] = []

    @classmethod
    def register(cls, name: str) -> Dog:
        dog = Dog._create()
        dog.trigger_decision(cls.Registered, name=name)
        return dog

    def add_trick(self, trick: str) -> None:
        self.trigger_decision(self.TrickAdded, trick=trick)

    def apply(self, decision: Event) -> None:
        """Applies event to aggregate."""
        match decision:
            case Dog.Registered(name=name):
                self.name = name
                self.tricks = []
            case Dog.TrickAdded(trick=trick):
                self.tricks.append(trick)
