from __future__ import annotations

import inspect
import weakref
from abc import ABC, ABCMeta, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import wraps
from types import FrameType, NoneType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Self,
    cast,
    get_args,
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
    Evolver,
    MutableAggregateProtocol,
    MutatorProtocol,
    Projector,
    StreamedProtocol,
)
from eventsourcing.utils import (
    to_snake_case,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from eventsourcing.persistence.streams import StreamsEventStore

NIL_UUID = UUID("00000000-0000-0000-0000-000000000000")
NIL_UUID_STR = str(NIL_UUID)


class AbstractDecision(ABC):
    def mutate[TState](self, obj: TState | None) -> TState | None:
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

    @abstractmethod
    def as_dict(self) -> dict[str, Any]:
        pass  # pragma: no cover

    def apply(self, obj: Any) -> None:  # noqa: B027
        pass


@dataclass(kw_only=True, frozen=True)
class GenericEnvelope[TDecision]:
    decision: TDecision
    event_id: UUID = field(default_factory=uuid4)
    metadata: dict[str, str] = field(default_factory=get_metadata)

    def mutate[TState](self, obj: TState | None) -> TState | None:
        with set_metadata(self.metadata, replace=True):
            return cast(MutatorProtocol, self.decision).mutate(obj)


@dataclass(kw_only=True, frozen=True)
class Tagged[TDecision](GenericEnvelope[TDecision]):
    tags: Sequence[str]


@dataclass(kw_only=True, frozen=True)
class Streamed[TDecision](GenericEnvelope[TDecision]):
    stream_id: str
    stream_position: int

    @override
    def mutate[TState](self, obj: TState | None) -> TState | None:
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
    an `@event`-decorated `__init__`) and delegates construction to `_create()`.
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

    Subclasses must decorate `__init__` with `@event` (unless intended to be
    abstract) and implement `_create()` to trigger the event and construct an
    instance from it.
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
    last_known_position: int | None
    _triggered_events: list[Tagged[TDecision]]

    def __new__(cls, *_: Any, **__: Any) -> Self:
        self = super().__new__(cls)
        self.last_known_position = None
        self._triggered_events = []
        return self

    @abstractmethod
    def consistency_boundary(
        self,
    ) -> Sequence[Selector] | Selector:
        raise NotImplementedError  # pragma: no cover

    def trigger_event[**P](
        self,
        decision_cls: Callable[P, TDecision],
        tags: Sequence[str] = (),
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> None:
        """
        Constructs new event and appends to list of uncommitted events.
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
        Drains list of triggered events.
        """
        collected, self._triggered_events = (
            self._triggered_events,
            list[Tagged[TDecision]](),
        )
        return collected


class GenericEnduringObject[
    TDecision,
](
    GenericPerspective[TDecision],
    CallTriggersDecision[TDecision],
):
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
        if self.continuity_id_name not in kwargs:
            kwargs[self.continuity_id_name] = self.id
        super().trigger_event(decision_cls, [self.id, *tags], *args, **kwargs)


class GenericGroup[
    TDecision,
](
    GenericPerspective[TDecision],
):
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
        objs = self._enduring_objects
        tags = [o.id for o in objs] + list(tags)
        new_event = Tagged(
            tags=tags,
            decision=decision_cls(*args, **kwargs),
        )
        for o in objs:
            new_event.mutate(o)
        self._triggered_events.append(new_event)


@dataclass(frozen=True)
class Selector:
    types: Sequence[type[AbstractDecision]] = ()
    tags: Sequence[str] = ()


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
    @abstractmethod
    def execute(self) -> None:
        """
        Triggers new events.
        """


class GenericQuerySlice[TDecision](
    GenericPerspective[TDecision],
    SupportsEventDecorator[TDecision],
):
    pass


class GenericAggregate[
    TDecision,
](
    CallTriggersDecision[TDecision],
):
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
        Drains list of new envelopes.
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
        Constructs new event and appends to list of uncommitted events.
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
    mutator: Evolver[TState, TEvent],
) -> Projector[TState, TEvent]:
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
