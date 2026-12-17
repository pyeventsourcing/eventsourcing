from __future__ import annotations

import inspect
import weakref
from abc import ABC, ABCMeta, abstractmethod
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import wraps
from types import FrameType, NoneType, UnionType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Self,
    TypeAliasType,
    Union,
    cast,
    final,
    get_args,
    get_origin,
    get_type_hints,
    override,
)
from uuid import UUID, uuid4

from eventsourcing.common import WorksWithDecisions
from eventsourcing.decorator import (
    CommandMethodDecorator,
    SupportsEventDecorator,
    coerce_args_to_kwargs,
    filter_kwargs_for_method_params,
    get_decorated_func,
)
from eventsourcing.errors import ProgrammingError
from eventsourcing.metadata import get_metadata, set_metadata
from eventsourcing.types import (
    EvolverFunc,
    MutableAggregateProtocol,
    MutatorProtocol,
    ProjectorFunc,
    StreamedProtocol,
)
from eventsourcing.utils import (
    to_snake_case,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from eventsourcing.persistence.streams import StreamsEventStore

NIL_UUID = UUID("00000000-0000-0000-0000-000000000000")
NIL_UUID_STR = str(NIL_UUID)


class AbstractDecision(ABC):
    """
    Abstract base class for immutable domain decision objects.

    Decisions represent pure domain facts without persistence concerns such as
    stream positions or tags. Concrete implementations are provided by
    `eventsourcing.pydantic.Decision`, `eventsourcing.msgspec.Decision`, and
    `eventsourcing.dataclasses.Decision`.
    """

    def mutate[TState](self, obj: TState | None) -> TState | None:
        """
        Evolves ``obj`` by invoking any method decorated with
        :func:`~eventsourcing.decorator.event` for ``(type(obj), type(self))``,
        followed by :meth:`apply`, and returns ``obj``.
        """
        assert obj is not None

        # Identify the function that was decorated.
        if decorated_func := get_decorated_func((type(obj), type(self))):
            # Select event attributes mentioned in function signature.
            self_dict = self.as_dict()
            kwargs = filter_kwargs_for_method_params(self_dict, decorated_func)

            # Call the original method with event attribute values.
            decorated_method = decorated_func.__get__(obj, type(obj))
            try:
                decorated_method(**kwargs)
            except TypeError as e:  # pragma: no cover
                # TODO: Write a test that does this...
                msg = (
                    f"Failed to apply {type(self).__qualname__} to "
                    f"{type(obj).__qualname__} with kwargs {kwargs}: {e}"
                )
                raise TypeError(msg) from e

        self.apply(obj)
        return obj

    def apply(self, obj: Any) -> None:  # noqa: B027
        """Optional hook for subclasses to mutate ``obj`` directly when applied."""

    @abstractmethod
    def as_dict(self) -> dict[str, Any]:
        """
        Returns the decision attributes as a `dict` for keyword-argument dispatch.
        """


@dataclass(kw_only=True, frozen=True)
class GenericEnvelope[TDecision]:
    """
    Base persistence envelope wrapping a `decision` together with its
    unique `event_id` and `metadata` dictionary.

    Concrete implementations are provided by `Tagged` and `Streamed`.
    """

    decision: TDecision
    event_id: UUID = field(default_factory=uuid4)
    metadata: dict[str, str] = field(default_factory=get_metadata)

    def mutate[TState](self, obj: TState | None) -> TState | None:
        """
        Applies the wrapped `decision` to ``obj`` while temporarily binding this
        envelope's `metadata` into the local metadata context variable via
        `~eventsourcing.metadata.set_metadata`.
        """
        with set_metadata(self.metadata, replace=True):
            return cast(MutatorProtocol, self.decision).mutate(obj)


@dataclass(kw_only=True, frozen=True)
class Tagged[TDecision](GenericEnvelope[TDecision]):
    """
    Persistence envelope for an `AbstractDecision` in a DCB event store, pairing
    the `~GenericEnvelope.decision` with its `tags`, `~GenericEnvelope.event_id`,
    and `~GenericEnvelope.metadata`.
    """

    tags: Sequence[str]


@dataclass(kw_only=True, frozen=True)
class Streamed[TDecision](GenericEnvelope[TDecision]):
    """
    Persistence envelope for an `AbstractDecision` in a stream-based event store,
    pairing the `~GenericEnvelope.decision` with its `stream_id`,
    `stream_position`, `~GenericEnvelope.event_id`, and
    `~GenericEnvelope.metadata`.
    """

    stream_id: str
    stream_position: int

    @override
    def mutate[TState](self, obj: TState | None) -> TState | None:
        """
        Applies the wrapped `~GenericEnvelope.decision` to a mutable aggregate,
        initialising ``id`` and ``version`` on the first event and validating
        sequential stream positions on subsequent events.
        """
        if obj is None:
            return super().mutate(obj)
        assert isinstance(obj, MutableAggregateProtocol)
        if obj.id == NIL_UUID_STR:
            # We received a shell, so initialise the `id` and `version`.
            obj.id = self.stream_id
            obj.version = self.stream_position

            # Apply the event to the aggregate.
            return super().mutate(obj)

        # Check this event belongs to this aggregate.
        assert self.stream_id == obj.id
        # Check this event is the next one for this aggregate.
        assert self.stream_position == obj.version + 1, (
            self.stream_position,
            obj.version,
        )
        # Apply the event to the aggregate (allow for exceptions to be raised
        # before mutating any values).
        obj = super().mutate(obj)

        # Increment the version number.
        if obj is not None:
            assert isinstance(obj, MutableAggregateProtocol)
            obj.version = self.stream_position

        return obj


# TODO: Adjust error messages in __call__ to say something like
#   like "can't call class that does not have a
#   decorated __init__ method"

# TODO: For convenience, make __call__ error out in the same way
#  as it would if the arguments didn't match the __init__
#  method and __init__was called directly, and verify the
#  event's __init__ is valid when initialising the class,
#  just like we do for event-sourced aggregates.


class MetaCallTriggersDecision(ABCMeta):
    """
    Metaclass that intercepts instantiation of concrete subclasses (those with
    an `~eventsourcing.decorator.event`-decorated ``__init__``) and delegates
    construction to ``_create()``.
    """

    def __call__[T](cls: type[T], *args: Any, **kwargs: Any) -> T:
        if cls in _abstract_enduring_object_classes:
            try:
                cls.__dict__["__init__"]
            except KeyError:
                msg = f"Class {cls} has no __init__ method"
                raise ProgrammingError(msg) from None
            msg = f"__init__ method on {cls} " f"is not decorated with @event decorator"
            raise ProgrammingError(msg) from None

        return cls._create(*args, **kwargs)  # type: ignore[attr-defined]


class CallTriggersDecision[TDecision](
    SupportsEventDecorator[TDecision],
    metaclass=MetaCallTriggersDecision,
):
    """
    Base class for objects whose instantiation triggers a domain event.

    Subclasses must decorate ``__init__`` with `~eventsourcing.decorator.event`
    (unless intended to be abstract) and implement ``_create()`` to trigger the
    event and construct an instance from it.
    """

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # Check a subclasse of EnduringObject has an __init__ method.
        try:
            init_method = cls.__dict__["__init__"]
        except KeyError:
            _abstract_enduring_object_classes.add(cls)
            return
        if not isinstance(init_method, CommandMethodDecorator):
            _abstract_enduring_object_classes.add(cls)
            return
        init_method.avoid_delegating_to_init_method = True

    @classmethod
    def _create(cls, *args: Any, **kwargs: Any) -> Self:
        """
        Subclasses should be implement this method to trigger an
        event and return an instance constructed using that event.
        """
        raise NotImplementedError


_abstract_enduring_object_classes = set[type[Any]]()


class GenericPerspective[
    TDecision,
](
    WorksWithDecisions[TDecision],
    ABC,
):
    """
    Abstract base class for DCB domain perspectives (`GenericCommandSlice`,
    `GenericQuerySlice`, `GenericEnduringObject`, and `GenericGroup`).

    Tracks `last_known_position` for optimistic concurrency control and collects
    newly triggered `Tagged` envelopes before persistence.
    """

    last_known_position: int | None
    _triggered_events: list[Tagged[TDecision]]

    def __new__(cls, *_: Any, **__: Any) -> Self:
        self = super().__new__(cls)
        self.last_known_position = None
        self._triggered_events = []
        return self

    def trigger_event[**P](
        self,
        decision_cls: Callable[P, TDecision],
        tags: Sequence[str] = (),
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        """
        Instantiates ``decision_cls``, wraps it in a `Tagged` envelope with ``tags``,
        mutates ``self``, and records the envelope for collection via
        `collect_triggered_events`.
        """
        self.check_decision_type(decision_cls)
        envelope = Tagged(
            tags=list(tags),
            decision=decision_cls(*args, **kwargs),
        )
        envelope.mutate(self)
        self._triggered_events.append(envelope)

    def collect_triggered_events(
        self,
    ) -> Sequence[Tagged[TDecision]]:
        """
        Drains and returns all pending `Tagged` events triggered on this perspective.
        """
        collected, self._triggered_events = (
            self._triggered_events,
            list[Tagged[TDecision]](),
        )
        return collected

    @abstractmethod
    def consistency_boundary(
        self,
    ) -> Sequence[Selector] | Selector:
        """
        Returns the `Selector` or sequence of selectors defining which historical
        events belong to this perspective's consistency boundary.
        """


class GenericEnduringObject[
    TDecision,
](
    GenericPerspective[TDecision],
    CallTriggersDecision[TDecision],
):
    """
    Base class for mutable, aggregate-like DCB domain models with a
    stable continuity `id` whose lifecycle spans multiple commands.

    Instantiating a concrete subclass, in the normal way by calling the
    class object, triggers the decision specified by its ``__init__``
    method's :func:`@event <eventsourcing.decorator.event>` decorator,
    populating its `continuity_id_name` field (e.g. ``dog_id`` for ``class Dog``)
    with the `id` value, and adding the `id` value as a tag to the decision envelope.

    Non-generic base classes are provided by
    `eventsourcing.pydantic.EnduringObject`, `eventsourcing.msgspec.EnduringObject`,
    and `eventsourcing.dataclasses.EnduringObject`.
    """

    id: str
    continuity_id_name: ClassVar[str]

    def __init_subclass__(
        cls,
        continuity_id_name: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init_subclass__(**kwargs)
        cls.continuity_id_name = (
            cls.__dict__.get("continuity_id_name", continuity_id_name)
            or to_snake_case(cls.__name__) + "_id"
        )
        assert cls.continuity_id_name.endswith("_id")

    @classmethod
    @override
    def _create(cls: type[Self], *args: Any, **kwargs: Any) -> Self:
        obj = cls.__new__(cls)

        def default_create_id() -> str:
            return f"{cls.continuity_id_name[:-3].replace('_', '-')}-{uuid4()!s}"

        create_id = getattr(cls, "create_id", default_create_id)

        init_kwargs = coerce_args_to_kwargs(obj.__init__, args, kwargs)  # type: ignore[misc]
        id_kwargs = filter_kwargs_for_method_params(init_kwargs, create_id)
        obj.id = init_kwargs.get(cls.continuity_id_name) or create_id(**id_kwargs)
        # Calling __init__ should trigger an event that
        # calls the original decorated __init__ method.
        obj.__init__(*args, **kwargs)  # type: ignore[misc]
        return obj

    @override
    def consistency_boundary(self) -> Selector:
        """Returns a `Selector` matching all events tagged with `id`."""
        return Selector(tags=[self.id])

    @override
    def trigger_event[**P](
        self,
        decision_cls: Callable[P, TDecision],
        tags: Sequence[str] = (),
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        """
        Triggers ``decision_cls`` tagged with ``[self.id, *tags]``, automatically
        supplying the `id` value for the decision's `continuity_id_name` attribute
        if omitted from ``kwargs``.
        """
        if self.continuity_id_name not in kwargs:
            kwargs[self.continuity_id_name] = self.id
        super().trigger_event(decision_cls, [self.id, *tags], *args, **kwargs)


class GenericGroup[
    TDecision,
](
    GenericPerspective[TDecision],
):
    """
    Base class for multi-entity DCB perspectives that coordinate decisions across
    two or more `GenericEnduringObject` instances within a single atomic
    consistency boundary.

    Subclasses declare participating enduring object types via ``__init__`` type
    annotations (captured on `classes`). Triggered events are automatically tagged
    with every member object's `~GenericEnduringObject.id` and applied to each
    member.

    Non-generic base classes are provided by
    `eventsourcing.pydantic.Group`, `eventsourcing.msgspec.Group`,
    and `eventsourcing.dataclasses.Group`.
    """

    _enduring_objects: list[GenericEnduringObject[TDecision]]
    classes: ClassVar[Sequence[type[GenericEnduringObject[Any]]]]

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # 1. Get all the type hints from the __init__ method
        try:
            hints = get_type_hints(cls.__init__)
        except NameError:
            # Collect locals from enclosing scopes in the defining module
            # (handles classes defined inside functions/test methods when
            # `from __future__ import annotations` is active)
            localns: dict[str, Any] = {}
            matching_frames = []
            frame: FrameType | None = inspect.currentframe()
            while frame is not None:
                if frame.f_globals.get("__name__") == cls.__module__:
                    matching_frames.append(frame)
                frame = frame.f_back
            for f in reversed(matching_frames):
                localns.update(f.f_locals)
            hints = get_type_hints(cls.__init__, localns=localns)

        extracted_classes: list[type[GenericEnduringObject[Any]]] = []

        for param_name, hint in hints.items():
            # Ignore the return type and 'self' (if it happens to be annotated)
            if param_name in ("return", "self"):
                continue

            # 2. Extract arguments from the Union
            # (e.g., Student | None becomes (Student, NoneType))
            args = get_args(hint)

            if args:
                # Filter out NoneType to just get the actual class
                extracted_classes.extend(arg for arg in args if arg is not NoneType)
            else:
                # If it wasn't a Union/Optional, just append the hint directly
                extracted_classes.append(hint)
        assert all(issubclass(cls, GenericEnduringObject) for cls in extracted_classes)
        cls.classes = extracted_classes

    def __new__(cls, *args: Any, **kwargs: Any) -> Self:
        self = super().__new__(cls, *args, **kwargs)
        self._enduring_objects = [
            a for a in args if isinstance(a, GenericEnduringObject)
        ]
        return self

    @override
    def consistency_boundary(self) -> Sequence[Selector]:
        """Returns the list of `Selector` objects for all member enduring objects."""
        return [o.consistency_boundary() for o in self._enduring_objects]

    @override
    def trigger_event[**P](
        self,
        decision_cls: Callable[P, TDecision],
        tags: Sequence[str] = (),
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        """
        Triggers ``decision_cls`` tagged with all member enduring object IDs (plus
        any extra ``tags``) and mutates each member object.
        """
        self.check_decision_type(decision_cls)
        objs = self._enduring_objects
        tags = [o.id for o in objs] + list(tags)
        new_event = Tagged(
            tags=tags,
            decision=decision_cls(*args, **kwargs),
        )
        for o in objs:
            new_event.mutate(o)
        self._triggered_events.append(new_event)


type DecisionTypeAtom = type[AbstractDecision] | TypeAliasType | UnionType
type DecisionTypeSpec = DecisionTypeAtom | Iterable[DecisionTypeAtom]


def expand_types(
    spec: DecisionTypeSpec,
) -> tuple[type[AbstractDecision], ...]:
    """
    Expands a `~eventsourcing.domain.AbstractDecision` class, union expression,
    PEP 695 ``type`` alias, or iterable thereof into a deduplicated tuple of
    concrete decision classes suitable for `~eventsourcing.domain.Selector.types`.
    """
    if isinstance(spec, type) and issubclass(spec, AbstractDecision):
        return (spec,)
    if isinstance(spec, TypeAliasType):
        return expand_types(spec.__value__)
    if get_origin(spec) in (Union, UnionType):
        return tuple(
            dict.fromkeys(t for arg in get_args(spec) for t in expand_types(arg))
        )
    if isinstance(spec, Iterable) and not isinstance(spec, (str, bytes)):
        return tuple(dict.fromkeys(t for item in spec for t in expand_types(item)))
    msg = f"Expected AbstractDecision subclass or union, got {spec!r}"
    raise TypeError(msg)


@dataclass(frozen=True, init=False)
class Selector:
    """
    Selection criteria for reading events and defining consistency boundaries
    in a Dynamic Consistency Boundaries (DCB) event store.

    Within a single selector, `types` are ORed and `tags` are ANDed (an empty
    sequence matches any type or tag). When multiple selectors are passed together,
    they are ORed.
    """

    types: tuple[type[AbstractDecision], ...]
    tags: tuple[str, ...]

    def __init__(
        self,
        types: DecisionTypeSpec = (),
        tags: Sequence[str] = (),
    ) -> None:
        object.__setattr__(self, "types", expand_types(types))
        object.__setattr__(self, "tags", tuple(tags))


_executed_slice_ids: set[int] = set()


def mark_slice_executed(slice_: object) -> None:
    slice_id = id(slice_)
    if slice_id in _executed_slice_ids:
        msg = f"{type(slice_).__name__} instance has already been executed"
        raise ProgrammingError(msg)
    _executed_slice_ids.add(slice_id)
    weakref.finalize(slice_, _executed_slice_ids.discard, slice_id)


class GenericCommandSlice[TDecision](
    GenericPerspective[TDecision],
    SupportsEventDecorator[TDecision],
    ABC,
):
    """
    Base class for single-use DCB vertical command slices executed via
    `~eventsourcing.application.GenericDcbApplication.do`.

    Subclasses define `~GenericPerspective.consistency_boundary`, project relevant
    state using `@event <eventsourcing.decorator.event>`-decorated methods, and
    implement `execute` to validate invariants and trigger new events.

    Non-generic base classes are provided by
    `eventsourcing.pydantic.CommandSlice`, `eventsourcing.msgspec.CommandSlice`,
    and `eventsourcing.dataclasses.CommandSlice`.
    """

    @abstractmethod
    def execute(self) -> None:
        """
        Validates command invariants against projected state and triggers new events.
        """


class GenericQuerySlice[TDecision](
    GenericPerspective[TDecision],
    SupportsEventDecorator[TDecision],
):
    """
    Base class for single-use DCB vertical query slices projected on-demand via
    `~eventsourcing.application.GenericDcbApplication.do`.

    Subclasses define `~GenericPerspective.consistency_boundary` and project read
    state using `~eventsourcing.decorator.event`-decorated methods.

    Non-generic base classes are provided by
    `eventsourcing.pydantic.QuerySlice`, `eventsourcing.msgspec.QuerySlice`,
    and `eventsourcing.dataclasses.QuerySlice`.
    """

    @final
    @override
    def trigger_event[**P](
        self,
        decision_cls: Callable[P, TDecision],
        tags: Sequence[str] = (),
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        msg = "Cannot trigger events on query slices"
        raise ProgrammingError(msg)


class GenericAggregate[
    TDecision,
](
    CallTriggersDecision[TDecision],
):
    """
    Base class for traditional stream-based mutable aggregates with a unique `id`
    and sequential `version`.

    Instantiating a concrete subclass triggers its
    `@event <eventsourcing.decorator.event>`-decorated ``__init__`` decision wrapped
    in a `Streamed` envelope at ``INITIAL_VERSION``.

    Non-generic base classes are provided by
    `eventsourcing.pydantic.Aggregate`, `eventsourcing.msgspec.Aggregate`,
    and `eventsourcing.dataclasses.Aggregate`.
    """

    id: str
    version: int
    INITIAL_VERSION = 1
    _triggered_events: list[Streamed[TDecision]]

    def __new__(cls, *_: Any, **__: Any) -> Self:
        self = super().__new__(cls)
        self._triggered_events = []
        self.id = NIL_UUID_STR
        self.version = cls.INITIAL_VERSION - 1
        return self

    def collect_triggered_events(
        self,
    ) -> Sequence[Streamed[TDecision]]:
        """
        Drains and returns all pending `Streamed` events triggered on this aggregate.
        """
        collected, self._triggered_events = (
            self._triggered_events,
            list[Streamed[TDecision]](),
        )
        return collected

    @classmethod
    @override
    def _create(cls, *args: Any, **kwargs: Any) -> Self:
        obj = cls.__new__(cls, *args, **kwargs)
        # create_id_kwargs = filter_kwargs_for_method_params(
        #     _coerce_args_to_kwargs(cls.create_id, args, kwargs),
        #     cls.create_id,
        # )
        create_id = getattr(cls, "create_id", lambda: str(uuid4()))
        create_id_kwargs = filter_kwargs_for_method_params(kwargs, create_id)
        obj.id = create_id(**create_id_kwargs)
        # Calling __init__ should trigger an event that
        # calls the original decorated __init__ method.
        obj.__init__(*args, **kwargs)  # type: ignore[misc]
        return obj

    @override
    def trigger_event[**P](
        self,
        decision_cls: Callable[P, TDecision],
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        """
        Instantiates ``decision_cls``, wraps it in a `Streamed` envelope at
        ``self.version + 1``, mutates ``self``, and records the envelope for
        collection via `collect_triggered_events`.
        """
        self.check_decision_type(decision_cls)
        envelope = Streamed(
            decision=decision_cls(*args, **kwargs),
            stream_id=self.id,
            stream_position=self.version + 1,
        )
        # print(
        #     f"Triggered {envelope.stream_id} version {envelope.stream_position}
        #     "
        # )
        envelope.mutate(self)
        self._triggered_events.append(envelope)

    def __eq__(self, other: object) -> bool:
        return type(self) is type(other) and self.__dict__ == other.__dict__

    def __hash__(self) -> int:
        raise NotImplementedError  # pragma: no cover


def projector[TState, TEvent](
    mutator: EvolverFunc[TState | None, TEvent],
) -> ProjectorFunc[TState, TEvent]:
    """
    Decorator that turns a single-event `~eventsourcing.types.EvolverFunc`
    function ``(state, event) -> state`` into a
    `~eventsourcing.types.ProjectorFunc` that folds an iterable of events
    into a final state.
    """

    @wraps(mutator)
    def projector_function(
        obj: TState | None, events: Iterable[TEvent]
    ) -> TState | None:
        for e in events:
            obj = mutator(obj, e)
        return obj

    return projector_function


@projector  # type: ignore[arg-type]
def evolve_aggregate[
    TState: MutableAggregateProtocol[Any],
](
    obj: TState | None,
    envelope: Streamed[Any],
) -> TState | None:
    """
    Default `~eventsourcing.types.ProjectorFunc` for mutable stream-based
    aggregates that delegates each `Streamed` envelope to `Streamed.mutate`.
    """
    return envelope.mutate(obj)


class EventSourcedLog[TDecision, SDecision]:
    """Constructs a sequence of domain events, like an aggregate.
    But unlike an aggregate the events can be triggered
    and selected for use in an application without
    reconstructing a current state from all the events.

    This allows an indefinitely long sequence of events to be
    generated and used without the practical restrictions of
    projecting the events into a current state before they
    can be used, which is useful e.g. for logging and
    progressively discovering all the aggregate IDs of a
    particular type in an application.
    """

    def __init__(
        self,
        event_store: StreamsEventStore[TDecision],
        stream_id: str,
        event_cls: type[SDecision],
    ):
        # TODO: Change `EventStore` to subclass WorksWithDecisions, then
        #  assert that event_cls is a subclass of its decision class.
        self.event_store = event_store
        self.stream_id = stream_id
        self.event_cls = event_cls

    def trigger_event(
        self,
        next_stream_position: int | None = None,
        **kwargs: Any,
    ) -> Streamed[TDecision]:
        """Constructs and returns a new log event."""
        return self._trigger_event(
            logged_cls=self.event_cls,
            next_stream_position=next_stream_position,
            **kwargs,
        )

    def _trigger_event(
        self,
        logged_cls: type[SDecision],
        next_stream_position: int | None = None,
        **kwargs: Any,
    ) -> Streamed[TDecision]:
        """Constructs and returns a new log event."""
        if next_stream_position is None:
            last_logged = self.get_last()
            if last_logged is None:
                next_stream_position = GenericAggregate.INITIAL_VERSION
            else:
                next_stream_position = last_logged.stream_position + 1

        return Streamed(
            stream_id=self.stream_id,
            stream_position=next_stream_position,
            decision=cast(TDecision, logged_cls(**kwargs)),
        )

    def get_first(self) -> StreamedProtocol[SDecision] | None:
        """Selects the first logged event."""
        try:
            return next(self.get(limit=1))
        except StopIteration:
            return None

    def get_last(self) -> StreamedProtocol[SDecision] | None:
        """Selects the last logged event."""
        try:
            return next(self.get(desc=True, limit=1))
        except StopIteration:
            return None

    def get(
        self,
        *,
        gt: int | None = None,
        lte: int | None = None,
        desc: bool = False,
        limit: int | None = None,
    ) -> Iterator[StreamedProtocol[SDecision]]:
        """Selects a range of logged events with limit,
        with ascending or descending order.
        """
        return cast(
            Iterator[StreamedProtocol[SDecision]],
            self.event_store.get(
                stream_id=self.stream_id,
                gt=gt,
                lte=lte,
                desc=desc,
                limit=limit,
            ),
        )
