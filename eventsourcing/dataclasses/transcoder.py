from __future__ import annotations

import dataclasses
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any, override
from uuid import UUID

import eventsourcing.persistence.common
from eventsourcing.dataclasses.immutable import Decision


class Transcoder(eventsourcing.persistence.common.AbstractTranscoder[Decision]):
    """
    Python dataclass-backed decision transcoder.
    """

    def __init__(self) -> None:
        self.encoder = json.JSONEncoder(
            default=self._dump_obj,
            separators=(",", ":"),
            ensure_ascii=False,
        )
        self.decoder = json.JSONDecoder()

    @override
    def encode(self, decision: Decision) -> bytes:
        """Encodes a decision object to bytes."""
        return self.encoder.encode(decision).encode("utf8")

    @override
    def decode(self, data: bytes, decision_class: type[Decision]) -> Decision:
        """Decodes bytes back into a decision instance."""
        return decision_class(**(json.loads(data)))

    def _dump_obj(self, obj: Any) -> Any:
        # Half-hearted attempt to dump values into JSON-encodable types.
        # If this isn't good enough, use pydantic or msgspec

        # 1. Handle collections JSON doesn't know about
        if isinstance(obj, (set, frozenset)):
            return list(obj)

        # 2. Handle specific built-in types
        if isinstance(obj, UUID):
            return str(obj)
        if isinstance(obj, (datetime, date)):
            return obj.isoformat()
        if isinstance(obj, Decimal):
            return str(obj)

        # 3. Handle dataclasses specifically
        if dataclasses.is_dataclass(obj):
            # We use __dict__ rather than dataclasses.asdict(obj) here.
            # This keeps it a shallow dictionary, allowing the JSONEncoder
            # to properly loop back into _dump_obj for nested UUIDs/dates!
            return obj.__dict__

        # 4. Fallback for any other custom classes
        try:  # pragma: no cover
            return obj.__dict__
        except AttributeError:
            msg = f"Can't dump {type(obj)} objects"
            raise TypeError(msg) from None
