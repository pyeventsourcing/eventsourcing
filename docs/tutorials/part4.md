# Part 4: Unit-Testing Slices with Given-When-Then

In Part 3, you tested `DogSchoolWithSlices` through an application instance. While integration tests are valuable, vertical slices are pure domain objects—they do not depend on an application, a repository, or a database.

Version 10 includes a built-in Given-When-Then (GWT) helper (`given` and `when`) for testing `CommandSlice` and `QuerySlice` classes directly in memory.

By the end of Part 4, you will have:

* Unit-tested `RegisterDog` and `AddTrick` command slices
* Verified that invariants fail when preconditions are not met
* Unit-tested `DogView` and verified that its consistency boundary filters out unrelated events

## 1. How Given-When-Then works with slices

A slice test follows three steps:

1. **Given** a sequence of previously recorded `Tagged` envelopes
2. **When** a `CommandSlice` or `QuerySlice` is evaluated against those events (only events matching the slice's `consistency_boundary()` are projected into the slice)
3. **Then** assert that the slice emitted the expected `Tagged` envelopes (and, for queries, inspect the returned slice)

Because `given()` and `when()` evaluate `consistency_boundary()` against the given events, your unit tests verify both your business rules **and** your `Selector` definitions at the same time.

## 2. Write unit tests for your slices

Create a file named `test_slices.py`:

```python
from eventsourcing import Tagged, given

from events import DogRegistered, TrickAdded
from slices import AddTrick, DogView, RegisterDog


def test_register_dog() -> None:
    cmd = RegisterDog(name="Fido")

    given().when(cmd).then(
        Tagged(
            decision=DogRegistered(dog_id=cmd.dog_id, name="Fido"),
            tags=[cmd.dog_id],
        )
    )


def test_add_trick() -> None:
    dog_id = "dog-1"

    given(
        Tagged(
            decision=DogRegistered(dog_id=dog_id, name="Fido"),
            tags=[dog_id],
        )
    ).when(
        AddTrick(dog_id=dog_id, trick="roll over")
    ).then(
        Tagged(
            decision=TrickAdded(dog_id=dog_id, trick="roll over"),
            tags=[dog_id],
        )
    )


def test_add_trick_requires_registered_dog() -> None:
    try:
        given().when(
            AddTrick(dog_id="dog-1", trick="roll over")
        ).then()
    except AssertionError:
        pass
    else:
        raise AssertionError("Expected AssertionError for unregistered dog")


def test_dog_view() -> None:
    dog_id = "dog-1"

    # Include an event for a different dog to verify consistency_boundary() filtering.
    view = (
        given(
            Tagged(
                decision=DogRegistered(dog_id=dog_id, name="Fido"),
                tags=[dog_id],
            ),
            Tagged(
                decision=TrickAdded(dog_id=dog_id, trick="roll over"),
                tags=[dog_id],
            ),
            Tagged(
                decision=TrickAdded(dog_id="dog-2", trick="sit"),
                tags=["dog-2"],
            ),
        )
        .when(DogView(dog_id=dog_id))
        .then()
    )

    assert view.was_registered is True
    assert view.summary == {"name": "Fido", "tricks": ("roll over",)}


if __name__ == "__main__":
    test_register_dog()
    test_add_trick()
    test_add_trick_requires_registered_dog()
    test_dog_view()
    print("All slice unit tests passed.")
```

Notice two helpful details:

* `then()` returns the evaluated slice instance, so for `QuerySlice` tests you can call `.then()` with no expected events and immediately assert against `view.summary`.
* If you prefer stating the action before the history, you can also write `when(slice_).given(...).then(...)` using `from eventsourcing import when`.

## 3. Run the unit tests

Run the script with `uv`:

```bash
uv run python test_slices.py
```

You should see:

```text
All slice unit tests passed.
```

These tests run in a fraction of a millisecond with zero infrastructure overhead, and work equally well under `pytest` or `unittest`.

## Next steps

In **Part 5: Read Models and Event Processing**, you will project events from `DogSchoolWithSlices` into a downstream read model using `DownstreamDcbPolicy` and `process()`.
