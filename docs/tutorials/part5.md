# Part 5: Read Models and Event Processing

So far, every query in our Dog School application has looked up a single dog by its ID. What if you want a cross-cutting view—such as a leaderboard of the most popular tricks across all dogs—without scanning every dog's history on each request?

In event sourcing, you solve this with a **read model** updated asynchronously by an **event processing policy**. Version 10 provides [`DownstreamDcbPolicy`](eventsourcing.pydantic.DownstreamDcbPolicy) (for projecting into a downstream DCB application) and [`ReadModelPolicy`](eventsourcing.projection.ReadModelPolicy) (for projecting into a custom SQL or key-value store). Both track their progress automatically using `TrackingInfo` so every upstream event is processed with exactly-once semantics across crashes and restarts.

By the end of Part 5, you will have:

* Built a `TrickLeaderboardPolicy` using `eventsourcing.pydantic.DownstreamDcbPolicy`
* Connected it to `DogSchoolWithSlices` using `policy.process(app)`
* Synchronised tests deterministically using `processor.wait_for(position)`

## 1. Define the read model's events and slices

Create a file named `read_model.py`. First, define a decision and two small slices for recording and querying trick counts:

```python
from collections import Counter

from eventsourcing import Selector, Tagged, event
from eventsourcing.pydantic import (
    CommandSlice,
    Decision,
    DownstreamDcbPolicy,
    QuerySlice,
)

from events import TrickAdded

LEADERBOARD_TAG = "trick-leaderboard"


class TrickCounted(Decision):
    trick: str


class CountTrick(CommandSlice):
    def __init__(self, trick: str) -> None:
        self.trick = trick

    def consistency_boundary(self) -> Selector:
        return Selector(types=[TrickCounted], tags=[LEADERBOARD_TAG])

    def execute(self) -> None:
        self.trigger_event(
            TrickCounted,
            [LEADERBOARD_TAG],
            trick=self.trick,
        )


class TrickLeaderboard(QuerySlice):
    def __init__(self) -> None:
        self.counts: Counter[str] = Counter()

    def consistency_boundary(self) -> Selector:
        return Selector(types=[TrickCounted], tags=[LEADERBOARD_TAG])

    @event(TrickCounted)
    def _(self, trick: str) -> None:
        self.counts[trick] += 1

    def most_common(self) -> list[tuple[str, int]]:
        return self.counts.most_common()
```

## 2. Define the event processing policy

Next, add `TrickLeaderboardPolicy` to `read_model.py`. Subclass [`DownstreamDcbPolicy`](eventsourcing.pydantic.DownstreamDcbPolicy) and implement [`policy(self, envelope)`](eventsourcing.projection.GenericDownstreamDcbPolicy.policy):

```python
class TrickLeaderboardPolicy(DownstreamDcbPolicy[Tagged[Decision]]):
    def policy(self, envelope: Tagged[Decision]) -> CommandSlice | None:
        match envelope.decision:
            case TrickAdded(trick=trick):
                cmd = CountTrick(trick=trick)
                self.app.repository.advance(cmd).execute()
                return cmd
            case _:
                return None
```

Whenever `policy()` returns a perspective (such as `cmd`), [`DownstreamDcbPolicy`](eventsourcing.projection.GenericDownstreamDcbPolicy) atomically saves both the newly triggered events and the upstream [`TrackingInfo`](eventsourcing.persistence.common.TrackingInfo) in its downstream application. Returning `None` skips the event while still recording the tracking position.

## 3. Run the event processor

Calling [`policy.process(app)`](eventsourcing.projection.GenericDownstreamDcbPolicy.process) starts a background [`EventProcessor`](eventsourcing.projection.EventProcessor) that subscribes to `app` and feeds each new envelope into `policy()`. Using both the policy and the processor as context managers ensures subscriptions and connections are closed cleanly.

Create a script named `run_projection.py`:

```python
from application_with_slices import DogSchoolWithSlices
from read_model import TrickLeaderboard, TrickLeaderboardPolicy

with (
    DogSchoolWithSlices() as app,
    TrickLeaderboardPolicy.construct() as policy,
    policy.process(app) as processor,
):
    # Register two dogs and teach them tricks.
    _, fido_id = app.register_dog("Fido")
    _, rex_id = app.register_dog("Rex")

    app.add_trick(fido_id, "roll over")
    app.add_trick(fido_id, "sit")
    last_position = app.add_trick(rex_id, "roll over")

    # Wait until the processor has caught up to the last recorded event.
    processor.wait_for(last_position)

    # Query the downstream read model.
    leaderboard = policy.app.do(TrickLeaderboard())
    assert leaderboard.most_common() == [("roll over", 2), ("sit", 1)]
    print("Trick leaderboard:", leaderboard.most_common())
```

Run the script:

```bash
uv run python run_projection.py
```

You should see:

```text
Trick leaderboard: [('roll over', 2), ('sit', 1)]
```

```{note}
If you want to project directly into a custom SQL table, Redis, or another external store instead of a downstream `DcbApplication`, subclass [`eventsourcing.ReadModelPolicy`](eventsourcing.projection.ReadModelPolicy) to define an event-processing policy and extend a tracking recorder to define a read model that it can work with. The [`policy.process(app)`](eventsourcing.projection.ReadModelPolicy.process) and [`processor.wait_for(...)`](eventsourcing.projection.EventProcessor.wait_for) workflow is identical.
```

## Next steps

Everything so far has run in memory. In **Part 6: Switching Persistence Backends**, you will run your Dog School application against **PostgreSQL** and **UmaDB** without changing a single line of domain or application code.
