from __future__ import annotations

from typing import override

import msgspec

import eventsourcing.persistence.common
from eventsourcing.msgspec.immutable import Decision


class Transcoder(eventsourcing.persistence.common.AbstractTranscoder[Decision]):
    """
    Msgspec-backed decision transcoder.
    """

    @override
    def encode(self, decision: Decision) -> bytes:
        """Encodes a decision object to bytes."""
        return msgspec.msgpack.encode(decision)

    @override
    def decode(self, data: bytes, decision_class: type[Decision]) -> Decision:
        """Decodes bytes back into a decision instance."""
        return msgspec.msgpack.decode(data, type=decision_class)
