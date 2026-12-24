# Part 2: Enduring Objects and Applications

In Part 1, you defined two standalone decision classes: `DogRegistered` and `TrickAdded`. In Part 2, you will put them to work by building an enduring object and an application that persists and reconstructs state from recorded events.

By the end of Part 2, you will have:

* A `Dog` enduring object using the `@event` decorator
* A `DogSchool` application backed by an in-memory event store
* Recorded events wrapped in `Tagged` envelopes with request metadata
* Verified state reconstruction and `NotFoundError` handling

## 1. Define an enduring object

The [`eventsourcing.pydantic.EnduringObject`](eventsourcing.pydantic.EnduringObject) class gives you an aggregate-like developer experience on top of Dynamic Consistency Boundaries (DCB).

Each enduring object has an `id` (automatically generated as a UUID string when created) and uses the `@event` decorator to connect command methods to the decisions they trigger. When you call a decorated method, it both triggers the decision and applies the state change. When the object is reconstructed later from stored events, the same method body is replayed to rebuild its state.

Create a file named `domain.py`:

```python
from eventsourcing import event
from eventsourcing.pydantic import EnduringObject

from events import DogRegistered, TrickAdded


class Dog(EnduringObject):
    @event(DogRegistered)
    def __init__(self, name: str) -> None:
        self.name = name
        self.tricks: list[str] = []

    @event(TrickAdded)
    def add_trick(self, trick: str) -> None:
        self.tricks.append(trick)
```

Notice that `Dog` does not need to pass `dog_id` manually to `DogRegistered` or `TrickAdded`. [`EnduringObject`](eventsourcing.pydantic.EnduringObject) automatically associates the generated `id` with the decision and tags the resulting envelope with `[dog.id]`.

## 2. Build the application

An application class encapsulates your domain model and wires up persistence infrastructure—an event store, a mapper, a transcoder, and a repository. By default, [`DcbApplication`](eventsourcing.pydantic.DcbApplication) uses an in-memory store ([`eventsourcing.popo`](/reference/popo)), so you can run and test it immediately with no database setup.

Create a file named `application.py`:

```python
from typing import TypedDict

from eventsourcing.pydantic import DcbApplication

from domain import Dog


class DogSummary(TypedDict):
    name: str
    tricks: tuple[str, ...]


class DogSchool(DcbApplication):
    def register_dog(self, name: str) -> tuple[int, str]:
        dog = Dog(name=name)
        position = self.save(dog)
        return position, dog.id

    def add_trick(self, dog_id: str, trick: str) -> int:
        dog = self.repository.get(dog_id, Dog)
        dog.add_trick(trick)
        return self.save(dog)

    def get_dog(self, dog_id: str) -> DogSummary:
        dog = self.repository.get(dog_id, Dog)
        return {"name": dog.name, "tricks": tuple(dog.tricks)}
```

Here is what `save()` and `repository.get()` do in each method:

* `self.save(dog)` collects any newly triggered envelopes from `dog`, appends them to the event store with an optimistic concurrency check, and returns the sequence position of the last recorded event.
* `self.repository.get(dog_id, Dog)` reads all events tagged with `dog_id`, replays them to reconstruct the `Dog` instance, and raises `NotFoundError` if no matching events exist.

## 3. Exercise the application and inspect envelopes

Create a script named `run_app.py` to exercise `DogSchool`, attach contextual metadata with `set_metadata`, inspect the stored `Tagged` envelopes, and verify `NotFoundError`:

```python
from eventsourcing import NotFoundError, set_metadata

from application import DogSchool
from events import DogRegistered, TrickAdded

app = DogSchool()

# Context attributes are attached to every envelope recorded in this block.
context_metadata = {"user_id": "user-123"}
with set_metadata(context_metadata):
    pos1, dog_id = app.register_dog("Fido")
    assert pos1 == 1

    pos2 = app.add_trick(dog_id, "roll over")
    assert pos2 == 2

    pos3 = app.add_trick(dog_id, "play dead")
    assert pos3 == 3

# Query reconstructed application state.
dog = app.get_dog(dog_id)
assert dog == {"name": "Fido", "tricks": ("roll over", "play dead")}

# Read all recorded envelopes from the event store.
envelopes = list(app.events.read())
assert len(envelopes) == 3

# Inspect the business decisions inside the envelopes.
assert envelopes[0].decision == DogRegistered(dog_id=dog_id, name="Fido")
assert envelopes[1].decision == TrickAdded(dog_id=dog_id, trick="roll over")
assert envelopes[2].decision == TrickAdded(dog_id=dog_id, trick="play dead")

# Inspect the envelope attributes (event_id, tags, metadata).
assert len({e.event_id for e in envelopes}) == 3
for envelope in envelopes:
    assert list(envelope.tags) == [dog_id]
    assert envelope.metadata == context_metadata

# Fetching an unknown ID raises NotFoundError.
try:
    app.get_dog("unknown-dog-id")
except NotFoundError:
    print("NotFoundError raised as expected for unknown dog ID.")

print(f"Registered {dog['name']} ({dog_id}) with tricks: {dog['tricks']}")
```

Run the script:

```bash
uv run python run_app.py
```

You should see output similar to:

```text
NotFoundError raised as expected for unknown dog ID.
Registered Fido (a1b2c3d4-...) with tricks: ('roll over', 'play dead')
```

## Next steps

You now have a working event-sourced application using an enduring object. In **Part 3: Refactoring to Vertical Slices**, you will split `Dog` into focused [`CommandSlice`](eventsourcing.pydantic.CommandSlice) and [`QuerySlice`](eventsourcing.pydantic.QuerySlice) classes—and see how both styles produce the exact same events.
