import eventsourcing.domain
from eventsourcing.dataclasses.application import (
    AggregatesApplication,
    AggregatesReadModelPolicy,
    DcbApplication,
    DcbReadModelPolicy,
)
from eventsourcing.dataclasses.immutable import (
    Decision,
    Immutable,
    ImmutableAggregate,
    ImmutableAggregateSnapshot,
)
from eventsourcing.dataclasses.mutable import (
    Aggregate,
    AggregateState,
    CommandSlice,
    EnduringObject,
    Group,
    MutableAggregateSnapshot,
    QuerySlice,
)
from eventsourcing.dataclasses.transcoder import Transcoder


class Selector(eventsourcing.domain.GenericSelector[Decision]):
    pass


__all__ = [
    "Aggregate",
    "AggregateState",
    "AggregatesApplication",
    "AggregatesReadModelPolicy",
    "CommandSlice",
    "DcbApplication",
    "DcbReadModelPolicy",
    "Decision",
    "EnduringObject",
    "Group",
    "Immutable",
    "ImmutableAggregate",
    "ImmutableAggregateSnapshot",
    "MutableAggregateSnapshot",
    "QuerySlice",
    "Selector",
    "Transcoder",
]
