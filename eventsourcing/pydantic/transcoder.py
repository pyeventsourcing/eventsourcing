from __future__ import annotations

from typing import override

import eventsourcing.persistence.common
from eventsourcing.pydantic.immutable import Decision


class Transcoder(eventsourcing.persistence.common.AbstractTranscoder[Decision]):
    """
    Pydantic-backed decision transcoder.
    """

    @override
    def encode(self, decision: Decision) -> bytes:
        """Encodes a decision object to bytes."""
        return decision.model_dump_json().encode()

    @override
    def decode(self, data: bytes, decision_class: type[Decision]) -> Decision:
        """Decodes bytes back into a decision instance."""
        return decision_class.model_validate_json(data.decode())
