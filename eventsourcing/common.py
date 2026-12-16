from __future__ import annotations

import contextlib
import os
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar, Self, overload, override

from eventsourcing.utils import EnvType, resolve_multi_generic_target

if TYPE_CHECKING:
    from types import TracebackType


class ClosingContextManager(ABC):
    """Abstract context manager that calls close on exit."""

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
        /,
    ) -> None:
        if exc_val is None:
            self.close()
        else:
            try:
                self.close()
            except Exception as close_error:
                if close_error is not exc_val:
                    note = f"Exception ignored during close(): {close_error!r}"
                    exc_val.add_note(note)

    @abstractmethod
    def close(self) -> None:
        """Releases resources held by this instance."""

    def __del__(self) -> None:
        """Calls close()."""
        with contextlib.suppress(Exception):
            self.close()


class Environment(dict[str, str]):
    """
    Case-insensitive, context-prefixed configuration mapping
    backed by environment variables.
    """

    def __init__(self, name: str = "", env: EnvType | None = None):
        super().__init__(env or {})
        self.name = name

    @staticmethod
    def with_os_environ(name: str, env: EnvType | None = None) -> Environment:
        """
        Constructs an `Environment` using `os.environ`, giving precedence
        to given values.
        """
        _env: dict[str, str] = {}
        _env.update(os.environ)
        if env is not None:
            _env.update(env)
        return Environment(name, _env)

    @overload
    def get(self, key: str, default: None = None, /) -> str | None:
        """Overload 1: No default provided, or explicitly None"""

    @overload
    def get(self, key: str, default: str, /) -> str:
        """Overload 2: Default is explicitly a string"""

    @overload
    def get[T](self, key: str, default: T, /) -> str | T:
        """# Overload 3: Default is some other type (PEP 695 syntax)"""

    @override
    def get[T](self, key: str, default: str | T | None = None, /) -> str | T | None:
        """
        Looks up ``key`` first under ``<NAME>_<KEY>`` and then ``<KEY>``,
        returning ``default`` if unset.
        """
        for _key in self.create_keys(key):
            value = super().get(_key, None)
            if value is not None:
                return value
        return default

    def create_keys(self, key: str) -> list[str]:
        """
        Returns candidate lookup keys for ``key`` ordered
        from context-prefixed to unprefixed.
        """
        keys = []
        if self.name:
            keys.append(self.name.upper() + "_" + key)
        keys.append(key)
        return keys


class WorksWithDecisions[TDecision]:
    """
    Generic base class validating at runtime that
    triggered or stored decisions match ``TDecision``.
    """

    works_with_decision_type: ClassVar[type[Any] | None] = None

    def __init_subclass__(cls, **kwargs: Any) -> None:
        """
        Initialises subclass by identifying which decision class it works with.
        """
        super().__init_subclass__(**kwargs)

        # Find the type arg for TDecision.
        if "works_with_decision_type" not in cls.__dict__:
            type_args = resolve_multi_generic_target(cls, WorksWithDecisions)
            assert len(type_args) == 1, type_args
            resolved_decision_type = type_args[0]
            cls.works_with_decision_type = resolved_decision_type

    @classmethod
    def check_decision_type(cls, decision_cls: Any) -> None:
        """
        Raises `TypeError` if ``decision_cls`` is not
        a subclass of `works_with_decision_type`.
        """
        if cls.works_with_decision_type is None:
            msg = f"{cls} has no decision type argument"
            raise TypeError(msg)
        requirement = getattr(decision_cls, "works_with_decision_type", decision_cls)
        if requirement is None:
            msg = f"{decision_cls} has no decision type argument"
            raise TypeError(msg)

        if not issubclass(requirement, cls.works_with_decision_type):
            msg = f"{requirement} mismatches {cls.works_with_decision_type}"
            raise TypeError(msg)
