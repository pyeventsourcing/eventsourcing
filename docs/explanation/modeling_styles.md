# Modeling Styles: Enduring Objects, Vertical Slices, and Functional Deciders

On top of [`DcbApplication`](eventsourcing.pydantic.DcbApplication), v10 supports three distinct modeling styles:

1. **Enduring objects** — object-oriented, aggregate-like entities and groups
2. **Vertical slices** — use-case-focused command and query objects
3. **Functional deciders** — pure functions (`initial_state`, `evolve`, `decide`) over immutable state unions

All three styles read and write the exact same [`Tagged`](eventsourcing.domain.Tagged) envelopes. You can mix them in the same application or refactor from one to another without migrating stored events.

## Enduring objects

An [`EnduringObject`](eventsourcing.pydantic.EnduringObject) groups related commands, state, and `@event` mutators into a single class, hydrated and saved through `self.repository.get()` and `self.save()`.

**Strengths**

* **Minimal boilerplate:** No command classes, state unions, or manual `read`/`append` loops. Hydration, tagging, and optimistic concurrency are handled automatically.
* **Idiomatic Python:** Reads like standard object-oriented Python (`dog.add_trick("roll over")`), making onboarding fast for teams coming from traditional web frameworks.
* **Clean escape hatch:** Because the underlying `Decision` classes are standalone, you can extract individual complex use cases into vertical slices later.

**Trade-offs**

* **Framework machinery under the hood:** Relies on metaclasses, `@event` descriptor binding, and bypassing `__init__` during replay, which can make stack traces less transparent than plain functions.
* **Mutable state and boolean flags:** State lives in mutable attributes (`self.is_confirmed`, `self.items`), so static type checkers cannot enforce lifecycle state transitions.
* **Replay hazard if misused:** Putting validation inside an `@event`-decorated method instead of a separate command method works in unit tests today, then breaks historical replay when business rules change.
* **Coarse consistency boundary:** Always reads and locks on *all* events tagged with the object's `id`, even when a command only cares about one event type.

See [Part 2: Enduring Objects and Applications](../tutorials/part2.md) for a walkthrough.

## Vertical slices

Vertical slices split each use case into its own [`CommandSlice`](eventsourcing.pydantic.CommandSlice) or [`QuerySlice`](eventsourcing.pydantic.QuerySlice), executed via `DcbApplication.do()`. Each slice declares its own [`Selector`](eventsourcing.domain.Selector)-based `consistency_boundary()`, projects only the state it needs, and (for commands) triggers new decisions in `execute()`.

**Strengths**

* **Exact consistency boundaries:** A command only reads and locks on the specific event types and tags relevant to its invariants—reducing contention and improving latency.
* **Natural cross-entity invariants:** A single slice can return multiple `Selector` objects to enforce rules spanning several entities (for example, checking both a student's enrolment limit and a course's capacity in one atomic decision).
* **No god objects:** Adding a new feature means adding a new slice rather than growing an existing entity class.
* **Built-in unit testing:** Slices can be tested directly in memory with `given()` and `when()`, verifying both business rules and `consistency_boundary()` filtering at the same time.

**Trade-offs**

* **More classes than enduring objects:** Each command and query is its own class, which can feel repetitive for simple CRUD-like entities.
* **Shared invariants require discipline:** If two command slices depend on the same projection logic, you either have to repeat the code,
  or share a helper or base class deliberately, rather than it being directly available in a single entity.

See [Part 3: Refactoring to Vertical Slices](../tutorials/part3.md) and [Part 4: Unit-Testing Slices with Given-When-Then](../tutorials/part4.md) for examples.

## Functional deciders

The **Decider** pattern (popularised by Jérémie Chassaing and TypeScript's Emmett library) models a domain with three pure functions—`initial_state()`, `evolve(state, event)`, and `decide(command, state)`—operating on [`Immutable`](eventsourcing.pydantic.Immutable) command and state unions.

**Strengths**

* **Zero framework magic:** Plain Python functions and immutable data. Trivial to step through in a debugger.
* **Illegal states are unrepresentable:** Modeling lifecycle phases as distinct classes (`EmptyShoppingCart | OpenedShoppingCart | ConfirmedShoppingCart`) lets `mypy`, `pyright`, and `match` statements enforce valid transitions at type-check time.
* **Replay safety by construction:** Because `decide` and `evolve` are physically separate functions, business validation can never leak into historical state reconstruction.
* **Purest unit tests:** Testing requires no repository or envelopes—just [`DeciderSpecification`](eventsourcing.testing.decider.DeciderSpecification) over pure functions.

**Trade-offs**

* **Higher ceremony in Python:** Requires defining command classes, event unions, state unions, and `match` blocks. Immutable dictionary updates are also more verbose in Python than in functional-first languages.
* **Manual application wiring:** You may need to write the `read -> fold -> decide -> append` loop in your `DcbApplication` subclass, including passing `cb` and `after=response.head` to `self.events.append()`, although [`Decider`](eventsourcing.decider.Decider), [`DcbApplication.decide()`](eventsourcing.application.GenericDcbApplication.decide), and [`DcbRepository.project()`](eventsourcing.application.DcbRepository.project) are provided to help with this.
* **Unfamiliar to OO-first teams:** Algebraic data types and functional folds can feel foreign to developers accustomed to Django or SQLAlchemy models.

See [How to Build a Functional Decider (Emmett Style)](../howto/functional_decider.md) for a complete implementation.

## Comparison

| Consideration | Enduring Objects | Vertical Slices | Functional Deciders |
| :--- | :--- | :--- | :--- |
| **Boilerplate** | Low | Medium | High |
| **Type-level state safety** | Moderate (runtime flags) | Moderate (per-slice state) | Strong (discriminated unions) |
| **Replay safety** | Medium (must separate commands from `@event`) | High (projections are read-only `@event` handlers) | High (`decide` and `evolve` are separate functions) |
| **Consistency boundary** | Coarse (all events for one ID) | Fine-grained (custom `Selector`s) | Fine-grained (custom `Selector`s) |
| **Cross-entity invariants** | Weak (requires `Group` or switching styles) | Strong (native multi-selector) | Strong (native multi-selector) |
| **Debuggability / "Magic"** | Moderate (metaclasses & decorators) | Low–Moderate (`@event` projection) | Transparent (plain functions) |
| **Long-term growth** | Can grow into god objects | Scales per use case | Scales cleanly by command/state |
| **Python team onboarding** | Fast | Fast | Moderate (slower for OO-first teams) |

## Which style should you choose?

There is no single "right" style for every domain, and you do not have to commit an entire codebase to one choice:

* **Start with `EnduringObject`** for simple, single-entity lifecycles and rapid prototyping. It gives you the fastest path to a working event-sourced application with minimal ceremony.
* **Reach for `CommandSlice` and `QuerySlice`** as soon as an entity grows beyond a handful of use cases, experiences write contention, or needs invariants that span multiple entities.
* **Choose a Functional Decider** when you are modeling a rich state machine with strict lifecycle transitions, when your team already favours functional programming, or when you want zero framework indirection in your core domain logic.

Because all three styles share the same `Decision` model and `DcbApplication` persistence layer, choosing one is never a one-way door. Start with the simplest style that fits your team and refactor individual use cases as your domain evolves.
