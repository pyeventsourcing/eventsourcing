# Part 6: Switching Persistence Backends

In Parts 1 through 5, your Dog School application ran entirely in memory using the default [`eventsourcing.popo`](/reference/popo) persistence module. Because your domain model, slices, and application classes are completely independent of persistence infrastructure, you can switch to **PostgreSQL** or **UmaDB** by passing an environment dictionary—without changing a single line of domain or application code.

By the end of Part 6, you will have:

* Added the `postgres` and `umadb` optional extras to your project
* Run your Dog School application against PostgreSQL and UmaDB
* Verified optimistic concurrency control with [`IntegrityError`](eventsourcing.errors.IntegrityError)

## 1. Install the persistence extras

Add the `postgres` and `umadb` extras to your project:

```bash
uv add "eventsourcing[pydantic,postgres,umadb]~=10.0.0b4"
```

## 2. Make the integration test persistence-friendly

When running against a durable database, the event store may already contain events from previous runs. Instead of assuming the first recorded event has position `1`, read the current `head` position first and assert relative to it. Also use the application as a context manager (`with cls(env=env) as app:`) so database connection pools are closed cleanly.

Create a file named `run_backends.py`:

```python
from eventsourcing import NotFoundError, set_metadata

from application import DogSchool
from application_with_slices import DogSchoolWithSlices
from events import DogRegistered, TrickAdded


def test_dog_school(
    cls: type[DogSchool | DogSchoolWithSlices],
    env: dict[str, str] | None,
    label: str,
) -> None:
    with cls(env=env) as app:
        head = app.events.recorder.head() or 0

        context_metadata = {"user_id": "user-123"}
        with set_metadata(context_metadata):
            pos1, dog_id = app.register_dog("Fido")
            assert pos1 == head + 1

            pos2 = app.add_trick(dog_id, "roll over")
            assert pos2 == head + 2

            pos3 = app.add_trick(dog_id, "play dead")
            assert pos3 == head + 3

        dog = app.get_dog(dog_id)
        assert dog == {"name": "Fido", "tricks": ("roll over", "play dead")}

        envelopes = list(app.events.read(after=head))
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

    print(f"Passed: {label}")
```

## 3. Run with PostgreSQL

Make sure PostgreSQL is running locally with a database and user named `eventsourcing` (password `eventsourcing`), then configure `PERSISTENCE_MODULE` to [`eventsourcing.postgres`](/reference/postgres).

Add the following to `run_backends.py`:

```python
postgres_env: dict[str, str] = {
    "PERSISTENCE_MODULE": "eventsourcing.postgres",
    "POSTGRES_DBNAME": "eventsourcing",
    "POSTGRES_HOST": "127.0.0.1",
    "POSTGRES_PORT": "5432",
    "POSTGRES_USER": "eventsourcing",
    "POSTGRES_PASSWORD": "eventsourcing",
}

if __name__ == "__main__":
    test_dog_school(DogSchool, env=None, label="Enduring object (in memory)")
    test_dog_school(DogSchoolWithSlices, env=None, label="Slices (in memory)")
    test_dog_school(DogSchool, env=postgres_env, label="Enduring object (Postgres)")
    test_dog_school(DogSchoolWithSlices, env=postgres_env, label="Slices (Postgres)")
```

Run it:

```bash
uv run python run_backends.py
```

The first time `DogSchool` connects to PostgreSQL, the infrastructure factory automatically creates the required DCB event, tag, and tracking tables.

## 4. Run with UmaDB

The [`eventsourcing_umadb`](/reference/umadb) persistence module adapts [UmaDB](https://umadb.io), a purpose-built
event store for Dynamic Consistency Boundaries written in Rust. You can start the UmaDB server in a separate terminal:

```bash
uv run umadb
```

Then add `umadb_env` to `run_backends.py`:

```python
umadb_env: dict[str, str] = {
    "PERSISTENCE_MODULE": "eventsourcing_umadb",
    "UMADB_URL": "http://127.0.0.1:50051",
}
```

And call `test_dog_school` with `umadb_env`:

```python
    test_dog_school(DogSchool, env=umadb_env, label="Enduring object (UmaDB)")
    test_dog_school(DogSchoolWithSlices, env=umadb_env, label="Slices (UmaDB)")
```

Re-run `uv run python run_backends.py` to see both `DogSchool` and `DogSchoolWithSlices` pass against all three backends.

## 5. Optimistic concurrency control

Every [`DcbApplication`](eventsourcing.application.GenericDcbApplication) enforces optimistic concurrency using the consistency boundary of the enduring object or slice being saved. If another writer appends a matching event after your slice was read, [`save()`](eventsourcing.application.GenericDcbApplication.save) raises [`IntegrityError`](eventsourcing.errors.IntegrityError) rather than overwriting or corrupting state.

Create `check_concurrency.py` to see this in action:

```python
from eventsourcing import IntegrityError

from application_with_slices import DogSchoolWithSlices
from slices import RegisterDog

with DogSchoolWithSlices() as app:
    # Two concurrent commands attempt to register the same dog ID.
    cmd1 = RegisterDog(dog_id="dog-1", name="Fido")
    cmd2 = RegisterDog(dog_id="dog-1", name="Rex")

    # Both advance to the same store position before either saves.
    app.repository.advance(cmd1).execute()
    app.repository.advance(cmd2).execute()

    # The first save succeeds.
    app.save(cmd1)

    # The second save conflicts on the consistency boundary and raises IntegrityError.
    try:
        app.save(cmd2)
    except IntegrityError:
        print("IntegrityError raised as expected on conflicting concurrent write.")
```

Run it:

```bash
uv run python check_concurrency.py
```

In production, you can wrap command handlers with [`@retry(IntegrityError, max_attempts=5)`](eventsourcing.utils.retry) from [`eventsourcing.utils`](/reference/utilities) to automatically re-read and retry conflicting commands.

## Next steps

Congratulations—you have built, refactored, unit-tested, projected, and persisted a complete v10 event-sourced application.

From here, explore the rest of the documentation:

* **How-Tos:**
  * Switching between [`eventsourcing.pydantic`](/reference/pydantic), [`eventsourcing.msgspec`](/reference/msgspec), and [`eventsourcing.dataclasses`](/reference/dataclasses)
  * Enabling [application-level encryption](/howto/encryption_and_compression) (`AESCipher`) and compression (`ZlibCompressor`)
  * Building traditional event-sourced aggregates with `Aggregate` and `AggregatesApplication`
  * Migrating an [existing application from v9 to v10](/howto/migrating_from_v9)
* **Explanations:**
  * Decisions and Envelopes
  * Dynamic Consistency Boundaries vs. Event Streams
  * [Choosing between Enduring Objects and Vertical Slices](/explanation/modeling_styles)
