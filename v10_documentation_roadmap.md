# `eventsourcing` v10.0.0 Documentation TODO

A prioritised checklist for completing the non-reference documentation and wiring all cross-links coherently before releasing `v10.0.0`.

> **Guiding rule:** Zero unfulfilled promises in `v10.0.0`. Every topic promised in tutorial "Next steps" or overview pages should either link to a real page or be trimmed before release.

---

## Phase 1: Core New Pages (Must-Have for `v10.0.0`)

These pages cover first-class v10 capabilities that already exist in code (and are promised at the end of Tutorial Part 6) but do not yet have non-reference guides.

- [ ] **1. Explanation: Subscriptions, Event Processing, and Cancellation** (`docs/explanation/subscriptions_and_event_processing.md`)
  - **Status:** Drafted in chat; ready to add and wire into `toctree`.
  - **Scope:**
    - Why `StopIteration` is reserved exclusively for bounded reads (`read()`, `get()`) and never raised by live subscriptions.
    - Gapless catch-up + push handover (`LISTEN`/`NOTIFY`, UmaDB gRPC, `POPO`).
    - Consumer-driven `break` (quiet `with` exit) vs. `stop()` (`CancelledByUserError`) vs. server disconnect (`OperationalError` / `CancelledByServerError`).
    - Blocking calls (`processor.wait()`, `processor.run_forever()`) vs. quiet context-manager teardown (`ClosingContextManager.__exit__` and `add_note()`).
    - Lifecycle contract summary table.
    - Avoiding stale UI reads after commands using `recorder.wait(context_name, position, timeout=...)` across processes vs. `processor.wait(position)` in single-process tests.
    - Production worker loop with `SIGTERM`/`SIGINT` handling.

- [ ] **2. How-To: Stream-Based Aggregates and Snapshots** (`docs/howto/aggregates_and_snapshots.md`)
  - **Why:** Tutorials Parts 1–6 and `functional_decider.md` all use `DcbApplication`. Stream-based event sourcing (`AggregatesApplication`) is a co-equal pillar of v10 and the *only* model supported by `eventsourcing.sqlite`.
  - **Scope:**
    - Defining mutable `Aggregate` subclasses with `@event(DecisionCls)` and `Streamed` envelopes.
    - Saving and reconstructing aggregates via `AggregatesApplication` (`app.save()`, `app.repository.get(id, Cls, version=...)`).
    - Functional / immutable stream aggregates using `ImmutableAggregate` and `@projector`.
    - Configuring automatic and manual snapshots (`is_snapshotting_enabled`, `snapshotting_intervals`, `take_snapshot()`, `MutableAggregateSnapshot`, `ImmutableAggregateSnapshot`).
    - Downstream stream projections with `DownstreamAggregatesPolicy` and `ProcessingEvent` (plus `EventSourcedLog` mention if keeping public).

- [ ] **3. Explanation: Dynamic Consistency Boundaries vs. Event Streams** (`docs/explanation/dcb_vs_streams.md`)
  - **Why:** Explicitly promised in `part6.md` ("Next steps") and central to v10's dual-model design.
  - **Scope:**
    - How stream coordinates (`Streamed`: `stream_id` + `stream_position`) differ from tag/type selection (`Tagged`: `tags` + `Selector` + global sequence `position`).
    - Optimistic concurrency comparison: per-stream sequential version check vs. `DcbAppendCondition(fail_if_events_match, after)`.
    - Cross-entity invariants: eventual consistency / process managers across streams vs. multi-selector atomic decisions in DCB.
    - Storage backend support matrix (`popo`, `postgres`, `sqlite`, `umadb`, external stream stores).
    - Decision guide: when to choose `AggregatesApplication` vs. `DcbApplication` (and how downstream policies can bridge between them, e.g. `AggregatesApplication` upstream -> `DownstreamDcbPolicy` or `TrackingRecorderPolicy` downstream).

- [ ] **4. Explanation: Decisions, Envelopes, and Metadata** (`docs/explanation/decisions_and_envelopes.md`)
  - **Why:** Explicitly promised in `part6.md` ("Next steps") and explains the single biggest conceptual shift from v9.
  - **Scope:**
    - Why pure domain facts (`AbstractDecision` / `Decision`) are decoupled from persistence coordinates (`GenericEnvelope`, `Tagged`, `Streamed`).
    - How `Decision` independence enables mixing or refactoring between `EnduringObject`, `CommandSlice`/`QuerySlice`, `Aggregate`, and functional deciders.
    - Contextual and causal metadata: `event_id`, `set_metadata()`, `get_metadata()`, `clear_metadata()` during replay, and automatic `correlation_id` / `causation_id` propagation via `DownstreamPolicy.metadata_policy()`.
    - Traceability and auditability for automated/agentic workflows.

---

## Phase 2: Focused How-To Guides (High Value, Concise)

Short, recipe-oriented pages that close remaining feature gaps and fulfil the rest of `part6.md`'s "Next steps".

- [ ] **5. How-To: Choose Between Pydantic, msgspec, and Dataclasses** (`docs/howto/serialization_flavours.md`)
  - **Why:** Promised in `part6.md` ("Switching between `eventsourcing.pydantic`, `eventsourcing.msgspec`, and `eventsourcing.dataclasses`").
  - **Scope:**
    - API parity table showing identical exports across all three modules (`Decision`, `Immutable`, `Aggregate`, `EnduringObject`, `Group`, `CommandSlice`, `QuerySlice`, `DcbApplication`, `AggregatesApplication`, `Downstream*Policy`, `Transcoder`).
    - Trade-offs: validation & ecosystem (`pydantic`) vs. raw speed & memory (`msgspec`) vs. zero third-party dependencies (`dataclasses`).
    - Supported field types out of the box (`UUID`, `datetime`, `Decimal`, `Enum`, nested `Immutable` value objects) and custom type handling.

- [ ] **6. How-To: Configure UmaDB** (`docs/howto/configuring_umadb.md`)
  - **Why:** Completes the persistence configuration trio alongside `configuring_postgres.md` and `configuring_sqlite.md`.
  - **Scope:**
    - Installing `eventsourcing[umadb]` and running UmaDB locally / in containers.
    - Environment variables (`PERSISTENCE_MODULE="eventsourcing_umadb"`, `UMADB_URL`, TLS / API key / auth settings).
    - Using UmaDB with `DcbApplication`, `BasicDcbApplication`, `DownstreamDcbPolicy`, and `EventProcessor` subscriptions.

- [ ] **7. How-To: Coordinate Multiple Entities with `Group` Perspectives** (`docs/howto/dcb_groups.md` *or* add a section to `modeling_styles.md` / `part2.md`)
  - **Why:** `Group` and `DcbRepository.get_group()` are exported by every serialization flavour and mentioned in `modeling_styles.md`, but have no code example in the docs.
  - **Scope:**
    - Declaring member `EnduringObject` types via `Group.__init__` type annotations (including `Entity | None`).
    - Reconstructing and saving atomic multi-entity decisions with `app.repository.get_group(GroupCls, id1, id2)` and `app.repository.save(group)`.
    - When to use `Group` vs. a multi-selector `CommandSlice`.

- [ ] **8. How-To: Evolve Event Schemas and Rename Decision Classes** (`docs/howto/schema_evolution.md`)
  - **Why:** Common production question before teams commit to a `10.0.0` schema.
  - **Scope:**
    - Moving or renaming `Decision` classes without breaking historical deserialisation using `register_topic("old.module:OldName", NewClass)` (and `@event(..., topic=...)` once implemented, or note `register_topic` as the canonical mechanism).
    - Adding optional fields with defaults and handling upcasting in Pydantic, msgspec, and dataclasses.

---

## Phase 3: Cross-Linking & Navigation Pass

Once Phases 1–2 are settled (or scoped for `10.0.0` vs. `10.1`), do a single pass to ensure every page connects cleanly.

- [ ] **Update `toctree` index files** (`docs/index.md` and/or section `index.md` files for `tutorials/`, `howto/`, `explanation/`):
  - Ensure every new Markdown file is registered in a `toctree` (no Sphinx `WARNING: document isn't included in any toctree`).
  - Order Explanations logically:
    1. `decisions_and_envelopes.md`
    2. `dcb_vs_streams.md`
    3. `modeling_styles.md`
    4. `subscriptions_and_event_processing.md`
- [ ] **Turn `docs/tutorials/part6.md` "Next steps" into real links:**
  - Replace the plain-text bullet lists at the bottom of `part6.md` with working relative links (`../howto/...`, `../explanation/...`), removing any item that is deferred past `10.0.0`.
- [ ] **Cross-link related pages bidirectionally:**
  - `part5.md` ("Read Models and Event Processing") -> link to `../explanation/subscriptions_and_event_processing.md` for `recorder.wait()` in web views and `run_forever()` in worker processes.
  - `part6.md` ("Switching Persistence Backends") -> link to `../howto/configuring_postgres.md` and `../howto/configuring_umadb.md`.
  - `installation.md` -> link to `howto/configuring_postgres.md`, `howto/configuring_sqlite.md`, and `howto/configuring_umadb.md` from the extras section.
  - `migrating_from_v9.md` -> link Section 2 to `../explanation/decisions_and_envelopes.md`, Section 3 to `../howto/aggregates_and_snapshots.md` and `../explanation/dcb_vs_streams.md`, and Section 4 to `../explanation/subscriptions_and_event_processing.md`.
  - `modeling_styles.md` -> link to `../explanation/dcb_vs_streams.md` (for teams deciding whether they want stream aggregates instead of DCB).

---

## Phase 4: Pre-`10.0.0` Sync & Verification Pass

Small alignment fixes between existing docs, exports, and docstrings spotted during review.

- [ ] **Sync `docs/howto/configuring_postgres.md` with updated Postgres identifiers:**
  - Update DCB table names from `<context>_events_event`, `<context>_events_tag`, `<context>_events_tracking` to `<context>_events`, `<context>_events_tags`, `<context>_tracking` (default `dcb_events`).
  - Update `POSTGRES_ENABLE_DB_FUNCTIONS` description from hardcoded `es_insert_events` to `<events_table>_insert_events`.
- [ ] **Sync top-level exports with `docs/howto/migrating_from_v9.md`:**
  - `migrating_from_v9.md` documents `eventsourcing.EventProcessor`; add `EventProcessor` (and consider `CancelledByUserError`, `CancelledByServerError`) to `eventsourcing/__init__.py` `__all__`.
- [ ] **Fix minor prose typo in `docs/howto/migrating_from_v9.md`:**
  - Section 4: `"v10 removes eventsourcing.system in continues with..."` -> `"v10 removes eventsourcing.system and continues with..."`.
- [ ] **Resolve `@event(..., topic=...)` note in `eventsourcing/decorator.py`:**
  - Either wire up `topic` registration in `decorator.py` and remove `(*not yet implemented in v10*)` from the docstring, or remove the `topic` parameter before `10.0.0` so the public signature doesn't advertise an unimplemented option.
- [ ] **Update version specifiers at release time:**
  - In `part1.md` and `part6.md`, update `~=10.0.0b1` to `~=10.0` (or `>=10.0,<11.0`) when cutting `10.0.0`.
- [ ] **Run Sphinx link and reference verification:**
  - Build docs with `-W --keep-going -n` (nitpicky mode) to catch any broken `{py:class}` / Markdown cross-references before tagging `10.0.0`.