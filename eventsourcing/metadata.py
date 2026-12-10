from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping

_ctx_event_metadata: contextvars.ContextVar[dict[str, str] | None] = (
    contextvars.ContextVar("ctx_event_metadata", default=None)
)


def get_metadata() -> dict[str, str]:
    """
    Copies metadata dict from context variable. Used to initialise event attribute.
    """
    current = _ctx_event_metadata.get()
    return current.copy() if current is not None else {}


@contextmanager
def set_metadata(
    metadata: Mapping[str, str], *, replace: bool = False
) -> Generator[None]:
    """
    Updates or overrides metadata in context variable. Used when triggering events.
    """

    token: contextvars.Token[dict[str, str] | None] | None = None
    try:
        if replace:
            token = _ctx_event_metadata.set(dict(metadata))
        else:
            existing = _ctx_event_metadata.get() or {}
            merged_metadata = {**existing, **metadata}
            token = _ctx_event_metadata.set(merged_metadata)
        yield
    finally:
        if token is not None:
            _ctx_event_metadata.reset(token)
        else:
            pass  # pragma: no cover


@contextmanager
def clear_metadata() -> Generator[None]:
    """
    Masks metadata with an empty dict. Used for safety when reconstructing events.
    """
    token: contextvars.Token[dict[str, str] | None] | None = None
    try:
        token = _ctx_event_metadata.set({})
        yield
    finally:
        if token is not None:
            _ctx_event_metadata.reset(token)
        else:
            pass  # pragma: no cover
