from __future__ import annotations

import dataclasses
import inspect
import typing
from abc import ABCMeta
from datetime import date, datetime
from decimal import Decimal
from functools import lru_cache
from typing import Any, Self, dataclass_transform, override
from uuid import UUID

import eventsourcing.domain
from eventsourcing.domain import Streamed


@dataclass_transform(frozen_default=True, kw_only_default=True)
class MetaImmutable(ABCMeta):
    def __call__(cls, **kwargs: Any) -> Any:
        validated_kwargs: dict[str, Any] = {}
        init_types = get_init_types(cls)

        for key, value in kwargs.items():
            if key in init_types:
                validated_kwargs[key] = coerce_value(init_types[key], value)
            else:
                validated_kwargs[key] = value

        return super().__call__(**validated_kwargs)

    def __new__(
        mcs,
        name: str,
        bases: tuple[type, ...],
        cls_dict: dict[str, Any],
    ) -> Any:
        event_cls = typing.cast(type[Any], super().__new__(mcs, name, bases, cls_dict))
        event_cls = dataclasses.dataclass(frozen=True, kw_only=True)(event_cls)

        typing.cast(Any, event_cls).__signature__ = inspect.signature(
            event_cls.__init__
        )
        return event_cls


@lru_cache
def get_init_types(cls: type[Any]) -> dict[str, Any]:
    # 1. Resolve all type hints for the class safely
    resolved_hints = typing.get_type_hints(cls)

    # 2. Filter down to only fields included in __init__
    return {
        field.name: resolved_hints[field.name]
        for field in dataclasses.fields(cls)
        if field.init
    }


class Immutable(metaclass=MetaImmutable):
    """
    Python dataclass-backed immutable value object.
    """


class Decision(Immutable, eventsourcing.domain.AbstractDecision):
    """
    Python dataclass domain decision object.
    """

    @override
    def as_dict(self) -> dict[str, Any]:
        """Returns the decision fields as a dictionary."""
        return self.__dict__.copy()


class ImmutableAggregate(Immutable):
    """
    Python dataclass-backed immutable aggregate state with ``id`` and ``version``.
    """

    id: str
    version: int


class ImmutableAggregateSnapshot(Decision):
    """
    Python dataclass-backed snapshot decision for an immutable aggregate.
    """

    @classmethod
    def take(cls, aggregate: ImmutableAggregate) -> Streamed[Self]:
        """Creates a streamed snapshot envelope from the aggregate."""
        aggregate_state = {
            field.name: getattr(aggregate, field.name)
            for field in dataclasses.fields(cls)
        }
        snapshot = cls(**aggregate_state)
        return Streamed(
            decision=snapshot,
            stream_id=aggregate.id,
            stream_position=aggregate.version,
        )


def coerce_value(expected_type: type[Any], value: Any) -> Any:  # noqa: PLR0911
    """Recursively coerces primitive/JSON types into their expected Python types."""
    # 1. Handle None and Any values safely
    if value is None or expected_type is Any:
        return value

    origin: Any = typing.get_origin(expected_type) or expected_type
    args = typing.get_args(expected_type)

    # 2. Handle Optional/Union types (e.g., int | None)
    if origin is typing.Union or getattr(origin, "__name__", "") == "UnionType":
        for arg_type in args:
            if arg_type is type(None):
                continue
            try:
                return coerce_value(arg_type, value)
            except (ValueError, TypeError):
                continue
        return value

    # 3. Handle Collections and collection subclasses (Lists, Sets, Tuples, Dicts)
    if isinstance(origin, type) and issubclass(origin, (list, set, frozenset)):
        if not args:
            return origin(value)
        item_type = args[0]
        return origin(coerce_value(item_type, item) for item in value)

    if (
        isinstance(origin, type)
        and issubclass(origin, tuple)
        and not hasattr(origin, "_fields")
    ):
        if not args:
            return origin(value)
        # Variable-length tuple: tuple[T, ...]
        if len(args) == 2 and args[1] is Ellipsis:
            item_type = args[0]
            return origin(coerce_value(item_type, item) for item in value)
        # Fixed-length tuple: tuple[T1, T2]
        return origin(
            coerce_value(arg_type, item)
            for arg_type, item in zip(args, value, strict=False)
        )

    if isinstance(origin, type) and issubclass(origin, dict):
        if len(args) != 2:
            return origin(value)
        key_type, val_type = args
        return origin({
            coerce_value(key_type, k): coerce_value(val_type, v)
            for k, v in value.items()
        })

    # 4. If it already matches the exact type, return as-is
    try:
        if isinstance(value, expected_type):
            return value
    except TypeError:
        # Catch errors if expected_type is an unhandled
        # subscripted generic (e.g., Sequence[int])
        pass

    # 5. Handle built-in types (and subclasses) that require specific string parsing
    if isinstance(origin, type) and issubclass(origin, UUID):
        return origin(str(value))
    if isinstance(origin, type) and issubclass(origin, datetime):
        return origin.fromisoformat(value)
    if isinstance(origin, type) and issubclass(origin, date):
        return origin.fromisoformat(value)
    if isinstance(origin, type) and issubclass(origin, Decimal):
        return origin(str(value))

    # 6. Handle nested standard dataclasses recursively
    if dataclasses.is_dataclass(expected_type) and isinstance(value, dict):
        init_types = get_init_types(expected_type)
        coerced_kwargs = {}
        for k, v in value.items():
            if k in init_types:
                coerced_kwargs[k] = coerce_value(init_types[k], v)
            else:
                coerced_kwargs[k] = v
        return expected_type(**coerced_kwargs)

    # 7. Fallback for custom objects or primitives
    if isinstance(value, dict):
        return expected_type(**value)

    try:
        return expected_type(value)  # pyright: ignore [reportCallIssue]
    except Exception:
        return value
