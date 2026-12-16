# How to Build a Functional Decider (Emmett Style)

If you prefer functional event sourcing—such as the **Decider** pattern popularised by Jérémie Chassaing and Oskar Dudycz's [Emmett](https://event-driven-io.github.io/emmett/) library—you do not need to use class-based
[`CommandSlice`](eventsourcing.pydantic.CommandSlice), [`QuerySlice`](eventsourcing.pydantic.QuerySlice),
[`EnduringObject`](eventsourcing.pydantic.EnduringObject), or [`Aggregate`](eventsourcing.pydantic.Aggregate) models.

Because `eventsourcing` v10 separates pure [`Decision`](eventsourcing.pydantic.Decision) objects from persistence
envelopes, you can model your domain with three pure functions (`initial_state`, `evolve`, and `decide`) and wire
them directly into [`DcbApplication`](eventsourcing.pydantic.DcbApplication).

## 1. Events, commands, state

Use [`Decision`](eventsourcing.pydantic.Decision) for events and [`Immutable`](eventsourcing.pydantic.Immutable) for commands and state unions.

Modeling each lifecycle phase as its own immutable class (`EmptyShoppingCart`, `OpenedShoppingCart`, `ConfirmedShoppingCart`)
lets Python's `match` statement and static type checkers enforce valid state transitions.

```{eval-rst}
.. literalinclude:: ../../examples/functional_decider/events.py
    :start-at: ProductItemAdded
```

```{eval-rst}
.. literalinclude:: ../../examples/functional_decider/commands.py
    :start-at: AddProductItem
```

```{eval-rst}
.. literalinclude:: ../../examples/functional_decider/states.py
    :start-at: EmptyShoppingCart
```

```{eval-rst}
.. literalinclude:: ../../examples/functional_decider/errors.py
    :start-at: ShoppingCartError
```

## 2. Decider functions

Write the `initial_state`, `evolve`, `decide` functions.

* **`initial_state()`** returns the starting state before any events exist.
* **`evolve(state, event)`** is a pure state transition function—no validation or side effects.
* **`decide(command, state)`** checks business rules against the current state and returns a list of new `Decision` objects (or raises a domain error).

Then, for convenience, bundle them into a [`Decider`](eventsourcing.decider.Decider), such as `cart_decider` below.

```{eval-rst}
.. literalinclude:: ../../examples/functional_decider/decider.py
    :start-at: initial_state
```

## 3. Persistence infrastructure

Create a thin [`DcbApplication`](eventsourcing.pydantic.DcbApplication) subclass with a `handle()` method that calls [`DcbApplication.decide()`](eventsourcing.application.GenericDcbApplication.decide) with `cart_decider` and the given command.

```{eval-rst}
.. literalinclude:: ../../examples/functional_decider/application.py
    :start-at: ShoppingCarts
```

Because `ShoppingCarts` inherits from `DcbApplication`, it automatically supports in-memory POPO, PostgreSQL, UmaDB, request metadata (`set_metadata`), and downstream `DownstreamDcbPolicy` / `TrackingRecorderPolicy` projections.

## 4. Given-When-Then tests

Because `initial_state`, `evolve`, and `decide` are pure functions, you can test `cart_decider` in isolation with a small [`DeciderSpecification`](eventsourcing.testing.decider.DeciderSpecification) harness:

```{eval-rst}
.. literalinclude:: ../../examples/functional_decider/test_shopping_cart.py
    :pyobject: TestShoppingCartDecider
```

## 5. Integration tests

We can also test that the `ShoppingCarts` application supports the full shopping cart lifecycle with a real database.

```{eval-rst}
.. literalinclude:: ../../examples/functional_decider/test_shopping_cart.py
    :pyobject: TestShoppingCartsApplication
```
