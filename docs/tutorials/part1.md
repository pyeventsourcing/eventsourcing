# Part 1: Project Setup and Modeling Decisions

In this tutorial, you will build an event-sourced **Dog School** application from scratch using version 10 of the Python `eventsourcing` library.

By the end of Part 1, you will have:

* A working Python project using `uv`
* An independent event model defined with Pydantic `Decision` classes
* Verified immutability, validation, and dictionary serialisation on your decisions

## 1. Create a project

Start by creating a new directory, initialising a `uv` project, and adding `eventsourcing` with the `pydantic` extra:

```bash
mkdir dog-school
cd dog-school
uv init
uv add "eventsourcing[pydantic]~=10.0.0b4"
```

This tutorial uses `eventsourcing.pydantic` for modeling and serialising events. Equivalent APIs are also available in `eventsourcing.msgspec` (install with the `msgspec` extra) and `eventsourcing.dataclasses` (no extra dependencies required). We will add database drivers for PostgreSQL and UmaDB later in Part 6.

## 2. Decisions and envelopes

In event sourcing, every change to application state is recorded as a fact about something that happened in the past.

Version 10 separates two concerns that are often mixed together:

* **Decisions** hold only pure business attributes (for example, a dog's ID, its name, or a trick it learned).
* **Envelopes** wrap a decision with technical and contextual metadata—such as an `event_id`, `tags` (or `stream_id` and `stream_position`), and request `metadata`.

Keeping business facts in standalone `Decision` classes makes your event model independent of how you structure your domain logic. Later in this tutorial, you will use the exact same decision classes with both enduring objects and vertical slices.

## 3. Define your decisions

Our dog school needs to record two kinds of business facts:

1. A dog was registered with a name.
2. A dog learned a new trick.

Create a file named `events.py` and define two subclasses of [`eventsourcing.pydantic.Decision`](eventsourcing.pydantic.Decision):

```python
from eventsourcing.pydantic import Decision


class DogRegistered(Decision):
    dog_id: str
    name: str


class TrickAdded(Decision):
    dog_id: str
    trick: str
```

Notice that `DogRegistered` and `TrickAdded` contain no infrastructure fields—no timestamps, no version numbers, and no stream metadata. They express only the business facts that happened.

## 4. Inspect immutability and validation

Because [`eventsourcing.pydantic.Decision`](eventsourcing.pydantic.Decision) is built on a frozen Pydantic [`BaseModel`](pydantic.BaseModel), your decisions are immutable, type-validated on construction, and ready for fast serialisation.

Create a quick check script `check_decisions.py` to try them out:

```python
from pydantic import ValidationError

from events import DogRegistered, TrickAdded

# Construct valid decisions.
registered = DogRegistered(dog_id="dog-1", name="Fido")
trick_added = TrickAdded(dog_id="dog-1", trick="roll over")

# Decisions support value equality and dictionary conversion.
assert registered == DogRegistered(dog_id="dog-1", name="Fido")
assert registered.as_dict() == {"dog_id": "dog-1", "name": "Fido"}
assert trick_added.as_dict() == {"dog_id": "dog-1", "trick": "roll over"}

# Decisions are immutable: recorded facts cannot be modified.
try:
    registered.name = "Rex"  # type: ignore[misc]
except ValidationError:
    print("Immutability enforced: cannot modify a recorded decision.")

# Field types are validated automatically.
try:
    DogRegistered(dog_id="dog-2", name=123)  # type: ignore[arg-type]
except ValidationError:
    print("Validation enforced: 'name' must be a string.")
```

Run the script with `uv`:

```bash
uv run python check_decisions.py
```

You should see:

```text
Immutability enforced: cannot modify a recorded decision.
Validation enforced: 'name' must be a string.
```

## Next steps

You now have a clean, validated event model. In **Part 2: Enduring Objects and Applications**, you will build a `Dog` enduring object and a `DogSchool` application to record and reconstruct state from these decisions.
