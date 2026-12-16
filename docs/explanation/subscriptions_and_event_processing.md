# Subscriptions, Event Processing, and Cancellation

Event-sourced systems read events in two fundamentally different ways:

1. **Bounded reads** reconstruct state up to a known point in the store so a command or query can make a decision.
2. **Live subscriptions** follow an event store indefinitely so downstream read models, projections, and workflows react as new events are committed.

Version 10 enforces a strict iterator and lifecycle contract across both modes so partial reads can never masquerade as complete history, interrupted blocking calls fail explicitly, and `with`-block resource teardown remains clean and predictable.

## Why `StopIteration` is reserved for bounded reads

When reconstructing a domain model—whether an [`Aggregate`](eventsourcing.pydantic.Aggregate), [`EnduringObject`](eventsourcing.pydantic.EnduringObject), [`Group`](eventsourcing.pydantic.Group), [`CommandSlice`](eventsourcing.pydantic.CommandSlice), [`QuerySlice`](eventsourcing.pydantic.QuerySlice), or [functional decider](../howto/functional_decider)—the application reads matching historical events from the store and folds them until the iterator raises `StopIteration`.

In Python, [`for`](https://docs.python.org/3/reference/compound_stmts.html#the-for-statement) loops, {py:class}`list`, and generator folds swallow {py:class}`StopIteration` silently as the normal end-of-sequence signal. In an event-sourced system, that silence carries an important domain guarantee: **every matching event that existed up to the read position has been seen**.

If a read iterator or subscription were allowed to terminate via {py:class}`StopIteration` when cancelled, disconnected, or timed out, a command handler could hydrate a model from an incomplete event history, believe invariants were satisfied, and append invalid new decisions.

To prevent silent partial reads:

* **Bounded read responses**—such as [`DcbEventStore.read()`](eventsourcing.persistence.dcb.DcbEventStore.read) and [`StreamsEventStore.get()`](eventsourcing.persistence.streams.StreamsEventStore.get)—raise {py:class}`StopIteration` *only* when all matching events in the requested range have been yielded.
* **Live subscriptions**—such as [`application_subscription()`](eventsourcing.application.SupportsApplicationSubscriptions.application_subscription) and recorder [`subscribe()`](eventsourcing.persistence.dcb.AbstractDcbRecorder.subscribe) methods—**never raise {py:class}`StopIteration`**. Because new events can always be recorded in the future, a subscription catches up to the current head and then blocks waiting for subsequent commits.

## Live subscriptions: catching up, blocking, and stopping

Calling [`app.application_subscription(after=...)`](eventsourcing.application.SupportsApplicationSubscriptions.application_subscription) on either [`DcbApplication`](eventsourcing.pydantic.DcbApplication) or [`AggregatesApplication`](eventsourcing.pydantic.AggregatesApplication) returns a context-managed iterator yielding `(envelope, tracking)` pairs—where `envelope` is [`Tagged`](eventsourcing.domain.Tagged) or [`Streamed`](eventsourcing.domain.Streamed), and `tracking` is [`TrackingInfo`](eventsourcing.persistence.common.TrackingInfo).

Push-backed subscriptions (such as PostgreSQL `LISTEN`/`NOTIFY`, UmaDB gRPC streams, and in-memory `POPO` listeners) register their notification listener *before* pulling existing events in batches. This guarantees a gapless handover from historical catch-up to real-time push notifications.

Because a subscription never exhausts the store, iteration ends in one of three ways:

1. **Consumer-driven `break` (quiet exit):** If your loop reads as many events as it needs and executes `break`, no further call to `__next__()` is made. Exiting the `with` block stops the subscription, unregisters listeners, joins background pull threads, and returns cleanly without raising an exception:

   ```python
   with app.application_subscription(after=0) as subscription:
       for envelope, tracking in subscription:
           if tracking.position >= target_position:
               break
   # Exits cleanly with no exception.
   ```

2. **User-initiated `stop()` ([`CancelledByUserError`](eventsourcing.errors.CancelledByUserError)):** Calling [`subscription.stop()`](eventsourcing.application.AbstractApplicationSubscription.stop) (for example, from another thread or a signal handler) unblocks any waiting `__next__()` call and raises [`CancelledByUserError`](eventsourcing.errors.CancelledByUserError). Calling `next(subscription)` *after* [`stop()`](eventsourcing.application.AbstractApplicationSubscription.stop) or after exiting the `with` block also raises [`CancelledByUserError`](eventsourcing.errors.CancelledByUserError).
3. **Server or database failure (`OperationalError`):** If the database drops the connection or a remote server terminates the stream, `__next__()` raises [`OperationalError`](eventsourcing.errors.OperationalError) (or its subclass [`CancelledByServerError`](eventsourcing.errors.CancelledByServerError)).

## Database-level event processing and atomic tracking

Downstream projections and durable workflows are defined as subclasses of [`DownstreamPolicy`](eventsourcing.projection.DownstreamPolicy):

* [`TrackingRecorderPolicy`](eventsourcing.projection.TrackingRecorderPolicy) — projects upstream envelopes into a materialised read model implementing [`AbstractTrackingRecorder`](eventsourcing.persistence.common.AbstractTrackingRecorder).
* [`DownstreamDcbPolicy`](eventsourcing.pydantic.DownstreamDcbPolicy) — reacts to upstream envelopes by returning a DCB perspective (or `None`) whose triggered events are appended atomically with upstream [`TrackingInfo`](eventsourcing.persistence.common.TrackingInfo).
* [`DownstreamAggregatesPolicy`](eventsourcing.pydantic.DownstreamAggregatesPolicy) — reacts to upstream envelopes by saving downstream aggregates onto a [`ProcessingEvent`](eventsourcing.application.ProcessingEvent) persisted atomically with upstream [`TrackingInfo`](eventsourcing.persistence.common.TrackingInfo).

Calling `policy.process(upstream)` (or `policy.process_self()` when a policy consumes from its own application) looks up [`position = max_tracked_position(name)`](eventsourcing.persistence.common.AbstractTrackingRecorder.max_tracked_position) in the downstream recorder, opens an [`application_subscription(after=position)`](eventsourcing.application.SupportsApplicationSubscriptions.application_subscription) directly against the upstream database, and starts a background [`EventProcessor`](eventsourcing.projection.EventProcessor).

Because subscriptions operate at the **database level** rather than through in-memory callbacks on a specific application instance, any number of stateless web workers can write to the upstream store concurrently while standalone [`EventProcessor`](eventsourcing.projection.EventProcessor) workers follow the committed sequence with atomic position tracking.

## Blocking consumer calls vs. context-manager teardown

[`EventProcessor`](eventsourcing.projection.EventProcessor) separates **blocking consumer calls** from **resource teardown**:

* **Blocking consumer calls are noisy when interrupted.**
  * [`processor.wait(position, timeout=1.0)`](eventsourcing.projection.EventProcessor.wait) blocks until the downstream tracking recorder has recorded at least `position`, raising {py:class}`TimeoutError` if the deadline expires, any unhandled exception raised by the policy or subscription thread, or [`CancelledByUserError`](eventsourcing.errors.CancelledByUserError) if [`processor.stop()`](eventsourcing.projection.EventProcessor.stop) was called.
  * [`processor.run_forever(timeout=None)`](eventsourcing.projection.EventProcessor.run_forever) blocks indefinitely in daemon/worker processes. It never returns `None`: it raises the policy or subscription exception on failure, {py:class}`TimeoutError` if `timeout` elapses, or [`CancelledByUserError`](eventsourcing.errors.CancelledByUserError) when [`processor.stop()`](eventsourcing.projection.EventProcessor.stop) is called.
* **Context-manager teardown is quiet unless an unraised error occurred.**
  * Exiting `with policy.process(upstream) as processor:` (or calling [`processor.close()`](eventsourcing.projection.EventProcessor.close)) stops the processor's subscription internally, joins its background threads, and closes both `upstream` and `policy`. Because `close()` itself requested the stop, the resulting subscription cancellation is treated as expected shutdown rather than an error.
  * If the background processing thread crashed earlier with an unhandled policy or database exception that you have not yet observed via `wait()` or `run_forever()`, [`close()`](eventsourcing.projection.EventProcessor.close) raises that exception on normal `with`-block exit so background failures are never silently lost.
  * If an exception is *already* unwinding the `with` block, [`ClosingContextManager.__exit__`](eventsourcing.common.ClosingContextManager) runs [`close()`](eventsourcing.projection.EventProcessor.close) to release threads and connections without replacing the active exception. Any secondary error encountered during [`close()`](eventsourcing.projection.EventProcessor.close) is attached to the in-flight exception via {py:meth}`BaseException.add_note`.

## Summary of the lifecycle contract

| Operation | Normal completion | `stop()` called | Background / backend failure |
| :--- | :--- | :--- | :--- |
| **Bounded read** (`read()`, `get()`) | Raises `StopIteration` when exhausted | Raises `CancelledByUserError` (if supported by backend) | Raises `PersistenceError` / `MapperDeserialisationError` |
| **`next(subscription)`** | Yields item or blocks (never `StopIteration`) | Raises `CancelledByUserError` | Raises `OperationalError` / `CancelledByServerError` |
| **`with subscription:` exit** (e.g. after `break`) | Quiet (`None`) | Quiet (`None`) | Quiet (`None`) |
| **`recorder.wait(pos)`** | Returns `None` once `pos` is tracked (or `TimeoutError`) | Raises `CancelledByUserError` (if `interrupt` is given and set)  | Raises `PersistenceError` |
| **`processor.wait(pos)`** | Returns `None` once `pos` is tracked (or `TimeoutError`) | Raises `CancelledByUserError` | Re-raises policy or subscription exception |
| **`processor.run_forever()`** | Never returns `None` (raises `TimeoutError` if timed out) | Raises `CancelledByUserError` | Re-raises policy or subscription exception |
| **`processor.close()` / `with processor:` exit** | Quiet (`None`) | Quiet (`None`) | Raises unobserved thread error (or attaches note if `with` block already raised) |


## Avoiding stale reads after commands (`recorder.wait()`)

In a typical production deployment, stateless web processes handle HTTP requests while separate worker processes run [`EventProcessor`](eventsourcing.projection.EventProcessor) instances in the background. Because read models are updated asynchronously, a user whose browser redirects from a command (`POST`) to a view (`GET`) can occasionally query the read model a few milliseconds before the worker has processed the new event.

Because command methods such as [`app.do(cmd)`](eventsourcing.application.GenericDcbApplication.do), [`app.repository.save(...)`](eventsourcing.application.DcbRepository.save), and [`app.save(...)`](eventsourcing.application.GenericAggregatesApplication.save) return the sequence `position` of the newly recorded events, you can achieve **read-your-own-writes consistency** without coupling your web servers to an [`EventProcessor`](eventsourcing.projection.EventProcessor) instance:

1. Return the recorded `position` from the command handler (for example, as a query parameter on a `303 See Other` redirect, in a session cookie, or as an API causal-consistency token).
2. In the view handler, call [`wait(context_name, position, timeout=...)`](eventsourcing.persistence.common.AbstractTrackingRecorder.wait) directly on the downstream's tracking recorder before querying.

```python
# 1. Command handler (Web Worker A): executes command and redirects with position.
position = upstream_app.add_trick(dog_id, "roll over")
redirect_url = f"/leaderboard?after={position}"

# 2. View handler (Web Worker B): waits on its own read-model handle, then queries.
# `context_name` matches `processor.name` (by default `upstream_app.environment.name`).
try:
    read_model.wait(
        context_name="DogSchoolWithSlices",
        position=after,
        timeout=1.0,
    )
except TimeoutError:
    # Optional: render the current view anyway with a "still updating" notice
    # if the background event processor is temporarily behind.
    pass

rows = read_model.get_leaderboard()
```

Two details make [`recorder.wait()`](eventsourcing.persistence.common.AbstractTrackingRecorder.wait) convenient in request handlers:

* **`None`-safe positions:** Passing `position=None` (for example, when no `?after=` parameter was supplied, or when an idempotent command recorded no events) returns immediately without querying the database.
* **Works for all downstream policy types:** For a [`TrackingRecorderPolicy`](eventsourcing.projection.TrackingRecorderPolicy), the read model itself is a tracking recorder. Event-sourced downstream applications ([`DownstreamDcbPolicy`](eventsourcing.pydantic.DownstreamDcbPolicy) or [`DownstreamAggregatesPolicy`](eventsourcing.pydantic.DownstreamAggregatesPolicy)) have a tracking recorder, so call `downstream_app.recorder.wait(...)`.

## Running an `EventProcessor` in tests vs. worker processes

In **single-process integration tests**, you hold the [`EventProcessor`](eventsourcing.projection.EventProcessor) instance directly. Prefer [`processor.wait(position)`](eventsourcing.projection.EventProcessor.wait) over `recorder.wait(...)` in tests: [`processor.wait()`](eventsourcing.projection.EventProcessor.wait) links waiting to the processor's stop signal, so if the background thread raises a policy error, [`processor.wait()`](eventsourcing.projection.EventProcessor.wait) aborts immediately and re-raises that exception rather than waiting for the timeout to expire:

```python
with (
    DogSchool(env=env) as upstream,
    DogStatsPolicy.construct(ReadModelCls, env=env) as policy,
    policy.process(upstream) as processor,
):
    position, _ = upstream.register_dog("Fido")
    processor.wait(position, timeout=5.0)
    assert processor.downstream.dog_count == 1
```

In a dedicated background worker process, wire OS shutdown signals to [`processor.stop()`](eventsourcing.projection.EventProcessor.stop), block on [`processor.run_forever()`](eventsourcing.projection.EventProcessor.run_forever), treat [`CancelledByUserError`](eventsourcing.errors.CancelledByUserError) as a clean exit, and allow [`OperationalError`](eventsourcing.errors.OperationalError) (including [`CancelledByServerError`](eventsourcing.errors.CancelledByServerError)) to trigger supervisor restarts or retry backoff:

```python
import signal
import time

from eventsourcing.errors import CancelledByUserError, OperationalError

shutdown_requested = False

while not shutdown_requested:
    try:
        with (
            DogSchool(env=env) as upstream,
            DogStatsPolicy.construct(ReadModelCls, env=env) as policy,
            policy.process(upstream) as processor,
        ):
            def handle_signal(signum: int, frame: object) -> None:
                global shutdown_requested
                shutdown_requested = True
                processor.stop()

            signal.signal(signal.SIGTERM, handle_signal)
            signal.signal(signal.SIGINT, handle_signal)

            processor.run_forever()
    except CancelledByUserError:
        break
    except OperationalError:
        if not shutdown_requested:
            time.sleep(2.0)
```
