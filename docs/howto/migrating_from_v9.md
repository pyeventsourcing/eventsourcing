# Migrating from v9 to v10

`eventsourcing` v10 refines the core architecture around **Python 3.12+**, native support for **Pydantic**, **msgspec**, and **Python dataclasses**, and a clean separation between pure domain **decisions** and persistence **envelopes**.

```{note}
**v9 remains supported.** Because v10 introduces new database columns and serialisation formats, there is no rush to move existing production systems off v9. Start new projects on v10, and migrate existing v9 systems when you want to take advantage of v10's capabilities.
```

## Why upgrade to v10?

**Modeling and developer experience**

* **Pure domain facts (`Decision`) and interchangeable modeling styles:** Domain events no longer inherit persistence fields like `originator_id`, `originator_version`, or `timestamp`. Separating pure business decision objects from persistence infrastructure envelopes (`Streamed` or `Tagged`) was a deliberate design goal to support multiple modeling styles faithfully—including the **functional decider** pattern (see [How to Build a Functional Decider](functional_decider.md)), vertical slices, enduring objects, and traditional aggregates. Because every style operates on the same `Decision` primitives, you can mix and match styles—or refactor smoothly from one to another—within the same project (see [Modeling Styles](../explanation/modeling_styles.md)).
* **Continued commitment to streams, aligned with DCB:** Stream-based event sourcing remains the most widely practiced form of event sourcing—and the model implemented by popular dedicated stores such as KurrentDB—so continuing strong, first-class support for streams is a core goal of v10 alongside the more recent approach called Dynamic Consistency Boundaries (DCB). v10 shares as much common machinery (`Decision`, transcoders, metadata, policies, `EventProcessor`) between streams and DCB as possible, and deliberately aligns naming, signatures, and structure as much as possible wherever genuine differences between the two approaches prevent complete unification.
* **Native Pydantic, msgspec, and dataclasses with end-to-end static typing:** Choose the modeling library that fits your project—nested value objects, `UUID`, `datetime`, `Decimal`, and enums are validated and serialised natively without custom transcoding classes—while Python 3.12 PEP 695 generics give `mypy`, `pyright`, and `pyrefly` full type inference across repositories, slices, projectors, and subscriptions.

**Production architecture**

* **Database-level subscriptions for horizontally scaled deployments:** v9's `eventsourcing.system` runners showed how "exactly-once semantics" can be implemented for event processing, but coupled downstream processors to application-level notification logs, which does not fit the most common production topology: horizontally scaled web servers accompanied by eventually consistent read models. v10's greatly improved `eventsourcing.projection` module subscribes directly to the event store at the database level rather than to a particular application instance—solving the problem of what a downstream worker should connect to, while preserving the same atomic tracking and **exactly-once semantics** as v9.
* **Durable workflows on DCB stores:** DCB recorders now support atomic upstream event tracking (`TrackingInfo`), which v9's DCB persistence layer lacked. Downstream components can now be event-sourced with DCB (`DownstreamDcbPolicy`), allowing process managers and multi-step durable workflows that are implemented with DCB to record new tagged decisions and advance their upstream tracking cursor in a single atomic transaction with exactly-once semantics.

**Event Modeling and agentic systems**

* **Event Modeling primitives for agentic software development:** v10 directly expresses the core building blocks of Event Modeling—commands and state changes (`CommandSlice`), state views (`QuerySlice` and read-model policies), automations (`EventProcessor`), and Given-When-Then specifications (`given` / `when`). Aligning directly with tools such as **EM Studio** and its buildkits gives both human developers and AI coding agents self-contained, verifiable vertical slices for agentic software development.
* **Traceability and explainability (`event_id` and `metadata`):** Every envelope—and every PostgreSQL and SQLite event table—now includes a unique `event_id` and a `metadata` dictionary. Correlation and causation IDs propagate automatically across event-processing policies, while actor, tool, or model context can be attached via context variables (`set_metadata`) without cluttering domain schemas. Together, unique event IDs and causal metadata turn the event store into a verifiable lineage of *why* each decision occurred—providing the traceability and explainability essential for auditing automated and agentic systems.

---

## Migration strategy: new store vs. in-place

v10 changes how events sit on disk in two ways:

1. **Database schemas:** PostgreSQL and SQLite event tables now have dedicated columns for `event_id` and `metadata`.
2. **Event payloads:** Native transcoders for Pydantic, msgspec, and dataclasses produce cleaner JSON/MsgPack payloads than v9's custom `JSONTranscoder` wrapper format (though `LegacyJSONTranscoder` is still available in `eventsourcing.dataclasses.legacy`).

Because Python cannot import v9 and v10 simultaneously in the same virtual environment—and because rewriting gives you clean native payloads—the recommended migration path is to migrate your v9 events into a new v10 event store, either by writing an event-processing component that
continuously reads from your v9 events store and writes to your new v10 event store, or by using a two-step export/import process:

1. **Export from v9 (in your v9 environment):** Iterate through `app.recorder.select_notifications(...)` (or `app.log`), reconstruct each v9 domain event, and write a neutral JSON Lines (`.jsonl`) stream containing `originator_id`, `originator_version`, `timestamp`, event type, and domain attributes.
2. **Import into v10 (in your v10 environment):** Read each line, instantiate the corresponding v10 `Decision` class, wrap it in a `Streamed` (or `Tagged`) envelope—storing the original v9 `timestamp` in `metadata={"recorded_at": ...}` if you want to preserve it—and append via `app.events.put([...])`.

Once your v10 event store is populated, start your v10 `EventProcessor` workers to build downstream read models.

---

## 1. Choose a serialization flavour

In v9, domain classes lived in `eventsourcing.domain` and `eventsourcing.dcb`. In v10, you import your modeling and application base classes from one of three parallel modules:

* `eventsourcing.pydantic` — Pydantic v2 models (`pip install "eventsourcing[pydantic]"`)
* `eventsourcing.msgspec` — `msgspec.Struct` models (`pip install "eventsourcing[msgspec]"`)
* `eventsourcing.dataclasses` — standard-library dataclasses (included in base `eventsourcing`)

All three modules export the **exact same class names**, pre-configured with a matching `Transcoder`. The examples and tables below use `eventsourcing.pydantic`; swap `pydantic` for `msgspec` or `dataclasses` if you prefer.

### Package-level imports (`eventsourcing`)

Core decorators, envelopes, metadata helpers, testing helpers, and common exceptions are exported directly from the top-level `eventsourcing` package:

| v9 | v10 |
| --- | --- |
| `eventsourcing.domain.event` (`@event` decorator)| `eventsourcing.event` |
| `eventsourcing.domain.datetime_now_with_tzinfo` | `eventsourcing.datetime_now_with_tzinfo` |
| `eventsourcing.application.AggregateNotFoundError` | `eventsourcing.NotFoundError` |
| `eventsourcing.persistence.IntegrityError` | `eventsourcing.IntegrityError` |
| `eventsourcing.dcb.domain.Selector` | `eventsourcing.Selector` |
| `eventsourcing.projection.Projection`| `eventsourcing.TrackingRecorderPolicy` |
| `eventsourcing.projection.ProjectionRunner` / `eventsourcing.projection.EventSourcedProjectionRunner` | `eventsourcing.EventProcessor` |
| *(new in v10)* infrastructural metadata| `eventsourcing.set_metadata`, `eventsourcing.get_metadata` |
| *(new in v10)* GWTs for DCB slices| `eventsourcing.given`, `eventsourcing.when` |
| *(new in v10)* GWTs for decider pattern| `eventsourcing.DeciderSpecification` |


### Modeling and application classes became generic (`eventsourcing.pydantic`)

| v9  | v10 |
| --- | --- |
| `eventsourcing.domain.DomainEvent` | {py:class}`eventsourcing.Tagged` and {py:class}`eventsourcing.Streamed` (persistence coordinates and infrastructural metadata) |
| `eventsourcing.application.Application` | `eventsourcing.application.GenericAggregatesApplication` |
| `eventsourcing.domain.Aggregate` | `eventsourcing.domain.GenericAggregate` |
| `eventsourcing.dcb.application.DcbApplication` | `eventsourcing.application.GenericDcbApplication` |
| `eventsourcing.dcb.domain.EnduringObject` | `eventsourcing.domain.GenericEnduringObject` |
| `eventsourcing.dcb.domain.Group` | `eventsourcing.domain.GenericGroup` |
| `eventsourcing.dcb.domain.Slice` | `eventsourcing.domain.GenericCommandSlice` / `GenericQuerySlice` |

### Non-generic serialization flavours (e.g. `eventsourcing.pydantic`)

*(Identical names are exported by `eventsourcing.msgspec` and `eventsourcing.dataclasses`.)*

| v9 | v10 (`pydantic` example) |
| --- | --- |
| `eventsourcing.domain.DomainEvent` | `eventsourcing.pydantic.Decision` (pure business domain event attributes)|
| `eventsourcing.application.Application` | `eventsourcing.pydantic.AggregatesApplication` |
| `eventsourcing.domain.Aggregate` | `eventsourcing.pydantic.Aggregate` |
| `eventsourcing.domain.Snapshot` | `eventsourcing.pydantic.MutableAggregateSnapshot` / `ImmutableAggregateSnapshot` |
| `eventsourcing.dcb.application.DcbApplication` | {py:class}`~eventsourcing.pydantic.DcbApplication` |
| `eventsourcing.dcb.domain.EnduringObject` | `eventsourcing.pydantic.EnduringObject` |
| `eventsourcing.dcb.domain.Group` | `eventsourcing.pydantic.Group` |
| `eventsourcing.dcb.domain.Slice` | `eventsourcing.pydantic.CommandSlice` / `QuerySlice` |
| `eventsourcing.system` |  *(not in v10)*|
| `eventsourcing.projection.EventSourcedProjection` | `eventsourcing.pydantic.DownstreamAggregatesPolicy` / `eventsourcing.pydantic.DownstreamDcbPolicy` |
| `eventsourcing.persistence.JSONTranscoder` | `eventsourcing.pydantic.Transcoder` |
|  *(new in v10)* event-sourced read model|  |

*(If you need v9's extensible JSON transcoder and custom `Transcoding` classes such as `UUIDAsHex`, `DecimalAsStr`, or `DatetimeAsISO`, they live in `eventsourcing.dataclasses.legacy` alongside `LegacyJSONTranscoder`.)*

---

## 2. Decisions and envelopes

In v9, `DomainEvent` (for streams) and `TaggedDecision` (for DCB) bundled domain attributes together with persistence attributes, and `@event("...")` could auto-generate nested event classes on an aggregate:

```python
# Before (v9)
from eventsourcing.domain import Aggregate, event


class Dog(Aggregate):
    @event("Registered")
    def __init__(self, name: str) -> None:
        self.name = name
        self.tricks: list[str] = []

    @event("TrickAdded")
    def add_trick(self, trick: str) -> None:
        self.tricks.append(trick)
```

In v10, declare explicit `Decision` subclasses containing only domain data, and pass those classes to `@event(...)`:

```python
# After (v10)
from eventsourcing import event
from eventsourcing.pydantic import Aggregate, Decision


class DogRegistered(Decision):
    name: str


class TrickAdded(Decision):
    trick: str


class Dog(Aggregate):
    @event(DogRegistered)
    def __init__(self, name: str) -> None:
        self.name = name
        self.tricks: list[str] = []

    @event(TrickAdded)
    def add_trick(self, trick: str) -> None:
        self.tricks.append(trick)
```

What changed:

* **Explicit `Decision` classes:** Top-level `Decision` classes replace auto-generated inner classes, making decisions reusable across aggregates, slices, deciders, and read models, and giving static type checkers full visibility.
* **Envelopes carry coordinates:** When `Dog` triggers an event, `Decision` is wrapped in a `Streamed` envelope (`stream_id`, `stream_position`, `event_id`, `metadata`). In a DCB model, `Decision` is wrapped in a `Tagged` envelope (`tags`, `event_id`, `metadata`).
* **String IDs:** `Aggregate.id` and `EnduringObject.id` are now `str` rather than `UUID` instances.
* **Context metadata:** To attach actor IDs, correlation/causation IDs, timestamps, or agent/tool invocation details to recorded events, wrap command execution in `with set_metadata({"actor_id": "..."}):` and read it during projection with `get_metadata()`.

---

## 3. Applications, aggregates, and DCB

### Stream-based applications

Subclass `AggregatesApplication` from your chosen modeling module:

```python
from eventsourcing.pydantic import AggregatesApplication


class DogSchool(AggregatesApplication):
    def register_dog(self, name: str) -> str:
        dog = Dog(name=name)
        self.save(dog)
        return dog.id

    def add_trick(self, dog_id: str, trick: str) -> None:
        dog = self.repository.get(dog_id, Dog)
        dog.add_trick(trick)
        self.save(dog)
```

Key updates from v9's `Application`:

* **Pass the class to `repository.get()`:** Call `self.repository.get(dog_id, Dog)` (or pass a custom `projector=`) so the repository knows how to project the stream and type-check the return value.
* **`save()` return value:** `self.save(dog)` returns the last recorded notification ID (`int | None`) rather than a `list[Recording]`.
* **Snapshots:** Configure automatic snapshots with `is_snapshotting_enabled = True` and `snapshotting_intervals = {Dog: 50}`, or call `app.take_snapshot(dog_id, Dog)`.
* **Subscriptions:** `app.application_subscription(after=..., topics=...)` uses `after` instead of `gt`, and yields `(Streamed, TrackingInfo)` pairs.

### DCB applications (migrating from `eventsourcing.dcb`)

The separate `eventsourcing.dcb` package from v9 has been folded into the main architecture, with APIs aligned as closely as possible to their stream-based counterparts:

* **Slices split into commands and queries:** v9's `Slice` is now `CommandSlice` (which implements `execute()` to validate invariants and trigger events) and `QuerySlice` (which projects read state on demand). Both are executed via `app.do(slice_instance)` on `DcbApplication`—returning the new sequence position (`int`) for a `CommandSlice`, or the populated slice itself for a `QuerySlice`.
* **Enduring objects and groups:** `EnduringObject` and `Group` work with `app.repository.save(..., tracking=...)`, `app.repository.get(id, Cls)`, `app.repository.get_many(...)`, `app.repository.get_group(GroupCls, *ids)`, and `app.repository.advance(perspective)`.
* **Continuity IDs on enduring objects:** `EnduringObject` automatically populates the decision's continuity ID attribute (e.g. `dog_id: str` on `DogRegistered` for `class Dog(EnduringObject)`) and tags triggered envelopes with `self.id`.

---

## 4. Projections and event processing (replacing `eventsourcing.system`)

In v9, `eventsourcing.system` (`System`, `ProcessApplication`, `SingleThreadedRunner`, `MultiThreadedRunner`) coordinated components through in-memory prompts and application-level notification logs. This module started as demonstration of the principle of "exactly-once semantics". While convenient inside a single process, this approach to propagating state is poorly suited to horizontally scaled web servers accompanied by eventually consistent read models—the most common deployment pattern—because when multiple stateless web workers write concurrently, there is no single upstream application object for a downstream processor to connect to.

v10 removes `eventsourcing.system` in continues with a greatly improved `eventsourcing.projection` module. Instead of coupling to a live upstream application instance, downstream event-processing components subscribe directly to the upstream event store database (via `application_subscription()`, e.g. PostgreSQL `LISTEN`/`NOTIFY` or UmaDB subscriptions). Any number of web workers can append events concurrently, while standalone read-model or workflow workers follow the database sequence directly—preserving the exact same atomic tracking and "exactly-once semantics" (atomically committing downstream state updates and the upstream tracking position in the same database transaction, plus resuming from the last recorded upstream position) as v9.

Downstream processing is expressed through **policies** driven by an **`EventProcessor`**:

* **`TrackingRecorderPolicy`** (exported from `eventsourcing`) — projects upstream events into a materialised view backed by a read-model implemented on top of a tracking recorder (replaces v9's `Projection`).
* **`DownstreamAggregatesPolicy`** (in `eventsourcing.pydantic`, etc.) — reacts to upstream events by updating aggregates in a downstream `AggregatesApplication` via `ProcessingEvent` (replaces v9's `ProcessApplication`).
* **`DownstreamDcbPolicy`** (in `eventsourcing.pydantic`, etc.) — reacts to upstream events by manipulating and returning a DCB perspective to save in a downstream `DcbApplication`. Because DCB recorders now persist `TrackingInfo` atomically alongside newly appended tagged events, you can build process managers and durable workflows directly against a DCB event store with exactly-once semantics.

To run any policy, instantiate an upstream application handle configured against the upstream database and call `policy.process(upstream_app)`, which returns a context-managed `EventProcessor`:

```python
with policy.process(upstream_app) as processor:
    notification_id = upstream_app.register_dog("Fido")
    processor.wait(notification_id)
```

*(Note: v9's `Tracking` dataclass has been renamed to `TrackingInfo` in `eventsourcing.persistence.common`.)*

---

## 5. Persistence modules and environment configuration

`eventsourcing.persistence` is now divided into three clear submodules:

* `eventsourcing.persistence.common` — shared interfaces (`AbstractTranscoder`, `AbstractCompressor`, `AbstractCipher`, `AbstractMapper`, `AbstractTrackingRecorder`, `TrackingInfo`, `BaseInfrastructureFactory`)
* `eventsourcing.persistence.streams` — stream storage (`StreamEvent`, `Notification`, `StreamsEventStore`, `StreamedDecisionMapper`, `StreamsInfrastructureFactory`, and stream recorder ABCs)
* `eventsourcing.persistence.dcb` — DCB storage (`DcbEvent`, `DcbSequencedEvent`, `DcbQuery`, `DcbQueryItem`, `DcbAppendCondition`, `DcbEventStore`, `TaggedDecisionMapper`, `DcbInfrastructureFactory`, and `AbstractDcbRecorder`, which now inherits from `AbstractTrackingRecorder`)

Storage backend modules are **unified across streams and DCB**:

* **`eventsourcing.postgres`** (`PERSISTENCE_MODULE="eventsourcing.postgres"`) supports both `AggregatesApplication` (via `PostgresFactoryStreams`) and `DcbApplication` (via `PostgresFactoryDcb`, including tracking tables), replacing the separate `eventsourcing.dcb.postgres_tt` module from v9.
* **`eventsourcing.popo`** (the default in-memory backend) supports both `AggregatesApplication` and `DcbApplication` (with tracking).
* **`eventsourcing.sqlite`** (`PERSISTENCE_MODULE="eventsourcing.sqlite"`) supports stream-based applications (`AggregatesApplication`) and tracking read models.
* **`eventsourcing_umadb`** (`PERSISTENCE_MODULE="eventsourcing_umadb"`, installed via `pip install "eventsourcing[umadb]"`) provides purpose-built DCB storage with native tracking in UmaDB.

Standard environment variables—including `PERSISTENCE_MODULE`, `POSTGRES_DBNAME`, `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `SQLITE_DBNAME`, `CREATE_TABLE`, `CIPHER_TOPIC`, `CIPHER_KEY`, and `COMPRESSOR_TOPIC`, along with upper-case context-name prefixes—work the same way as in v9. See [How to Configure Encryption and Compression](encryption_and_compression.md) for security settings.
