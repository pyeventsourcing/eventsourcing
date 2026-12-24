# Part 3: Refactoring to Vertical Slices

In Part 2, the `Dog` enduring object handled three separate use cases in one class: registering a dog, adding a trick, and querying a dog's current state.

Keeping related behaviour together in an enduring object is convenient while a model is small. As an application grows, however, a single object can accumulate dozens of use cases, fields, and invariants.

Because your event model (`DogRegistered` and `TrickAdded`) is completely independent of `Dog`, version 10 lets you refactor any—or all—of your use cases into **vertical slices** without changing the recorded events.

By the end of Part 3, you will have:

* Split `Dog` into `RegisterDog`, `AddTrick`, and `DogView` slices
* Built `DogSchoolWithSlices` using `DcbApplication.do()`
* Verified with a shared test that both implementations produce identical events

## 1. Anatomy of a vertical slice

Each vertical slice focuses on a single use case and expresses up to four things:

1. **Parameters** in `__init__()`
2. **Consistency boundary** in `consistency_boundary()`, returning one or more `Selector` objects specifying which event types and tags matter to this use case
3. **Projection** using `@event` methods to build only the minimal state needed for this use case
4. **Decision logic** in `execute()` (for [`CommandSlice`](eventsourcing.pydantic.CommandSlice) only) that checks invariants and calls `self.trigger_event(...)`

[`QuerySlice`](eventsourcing.pydantic.QuerySlice) omits `execute()` because queries only read and project state.

## 2. Define the slices

Create a file named `slices.py`:

```python
from eventsourcing import Selector, event
from eventsourcing.pydantic import CommandSlice, QuerySlice

from events import DogRegistered, TrickAdded


class RegisterDog(CommandSlice):
    def __init__(self, dog_id: str, name: str) -> None:
        self.dog_id = dog_id
        self.name = name
        self.was_registered = False

    def consistency_boundary(self) -> Selector:
        return Selector(types=self.event_types, tags=[self.dog_id])

    @event(DogRegistered)
    def _(self) -> None:
        self.was_registered = True

    def execute(self) -> None:
        assert not self.was_registered
        self.trigger_event(
            DogRegistered,
            [self.dog_id],
            dog_id=self.dog_id,
            name=self.name,
        )


class AddTrick(CommandSlice):
    def __init__(self, dog_id: str, trick: str) -> None:
        self.dog_id = dog_id
        self.new_trick = trick
        self.was_registered = False

    def consistency_boundary(self) -> Selector:
        return Selector(types=self.event_types, tags=[self.dog_id])

    @event(DogRegistered)
    def _(self) -> None:
        self.was_registered = True

    def execute(self) -> None:
        assert self.was_registered
        self.trigger_event(
            TrickAdded,
            [self.dog_id],
            dog_id=self.dog_id,
            trick=self.new_trick,
        )


class DogView(QuerySlice):
    def __init__(self, dog_id: str) -> None:
        self.dog_id = dog_id
        self.was_registered = False
        self.name = ""
        self.tricks: list[str] = []

    def consistency_boundary(self) -> Selector:
        return Selector(types=self.event_types, tags=[self.dog_id])

    @event(DogRegistered)
    def _(self, name: str) -> None:
        self.was_registered = True
        self.name = name

    @event(TrickAdded)
    def _(self, trick: str) -> None:
        self.tricks.append(trick)
```

Look closely at `AddTrick.consistency_boundary()` compared to `Dog`:

* `AddTrick` only selects `DogRegistered` events for `self.dog_id`—it does **not** need to replay previous `TrickAdded` events just to verify that the dog exists.
* `DogView` uses `self.event_types`, a convenience attribute automatically populated with every decision class decorated with `@event` on the slice (`[DogRegistered, TrickAdded]`).

## 3. Build the slice-based application

[`DcbApplication`](eventsourcing.pydantic.DcbApplication) provides a [`do()`](eventsourcing.application.GenericDcbApplication.do) method tailored for vertical slices:

* Passing a [`CommandSlice`](eventsourcing.pydantic.CommandSlice) advances it with matching events from the store, calls `execute()`, saves any new events with the slice's consistency boundary as the append condition, and returns the new sequence position (`int`).
* Passing a [`QuerySlice`](eventsourcing.pydantic.QuerySlice) advances it with matching events and returns the slice instance itself.

Create a file named `application_with_slices.py`.

```python
from typing import TypedDict
from uuid import uuid4

from eventsourcing import NotFoundError
from eventsourcing.pydantic import DcbApplication

from slices import AddTrick, DogView, RegisterDog


class DogSummary(TypedDict):
    name: str
    tricks: tuple[str, ...]


class DogSchoolWithSlices(DcbApplication):
    def register_dog(self, name: str) -> tuple[int, str]:
        cmd = RegisterDog(dog_id=f"dog-{uuid4()!s}", name=name)
        return self.do(cmd), cmd.dog_id

    def add_trick(self, dog_id: str, trick: str) -> int:
        return self.do(AddTrick(dog_id=dog_id, trick=trick))

    def get_dog(self, dog_id: str) -> DogSummary:
        view = self.do(DogView(dog_id))
        if not view.was_registered:
            raise NotFoundError(dog_id)
        return {"name": view.name, "tricks": tuple(view.tricks)}
```

## 4. Prove event-level compatibility

Because `DogSchool` and `DogSchoolWithSlices` expose the exact same application interface and record the exact same decisions, you can run one integration test against both.

Create `test_dog_school.py`:

```python
from eventsourcing import NotFoundError, set_metadata

from application import DogSchool
from application_with_slices import DogSchoolWithSlices
from events import DogRegistered, TrickAdded


def test_dog_school(cls: type[DogSchool | DogSchoolWithSlices]) -> None:
    app = cls()

    context_metadata = {"user_id": "user-123"}
    with set_metadata(context_metadata):
        pos1, dog_id = app.register_dog("Fido")
        assert pos1 == 1

        pos2 = app.add_trick(dog_id, "roll over")
        assert pos2 == 2

        pos3 = app.add_trick(dog_id, "play dead")
        assert pos3 == 3

    dog = app.get_dog(dog_id)
    assert dog == {"name": "Fido", "tricks": ("roll over", "play dead")}

    envelopes = list(app.events.read())
    assert len(envelopes) == 3
    assert envelopes[0].decision == DogRegistered(dog_id=dog_id, name="Fido")
    assert envelopes[1].decision == TrickAdded(dog_id=dog_id, trick="roll over")
    assert envelopes[2].decision == TrickAdded(dog_id=dog_id, trick="play dead")

    for envelope in envelopes:
        assert list(envelope.tags) == [dog_id]
        assert envelope.metadata == context_metadata

    try:
        app.get_dog("unknown-dog-id")
    except NotFoundError:
        pass
    else:
        raise AssertionError("Expected NotFoundError")

    print(f"Passed: {cls.__name__}")


if __name__ == "__main__":
    test_dog_school(DogSchool)
    test_dog_school(DogSchoolWithSlices)
```

Run it:

```bash
uv run python test_dog_school.py
```

You should see:

```text
Passed: DogSchool
Passed: DogSchoolWithSlices
```

Because both styles share the same event model and store format, you can even mix enduring objects and vertical slices inside the same application—using enduring objects where they fit and reaching for vertical slices whenever a use case needs a narrower or cross-entity consistency boundary.

## Next steps

In **Part 4: Unit-Testing Slices with Given-When-Then**, you will test your vertical slices directly in memory using `given()` and `when()`, with no application or persistence layer required.
