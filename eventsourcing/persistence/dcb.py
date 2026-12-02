from __future__ import annotations

from typing import TYPE_CHECKING

from eventsourcing.dcb.api import DcbEvent
from eventsourcing.domain import TaggedEvent
from eventsourcing.utils import get_topic, resolve_topic

if TYPE_CHECKING:
    from eventsourcing.persistence.common import Cipher, Compressor, Transcoder
    from eventsourcing.types import TaggedEventProtocol


class TaggedEventMapper[TDecision]:
    def __init__(
        self,
        transcoder: Transcoder[TDecision],
        compressor: Compressor | None = None,
        cipher: Cipher | None = None,
    ):
        self.transcoder = transcoder
        self.compressor = compressor
        self.cipher = cipher

    def to_dcb_event(self, event: TaggedEventProtocol[TDecision]) -> DcbEvent:
        data = self.transcoder.encode(event.decision)
        if self.compressor:
            data = self.compressor.compress(data)
        if self.cipher:
            data = self.cipher.encrypt(data)
        return DcbEvent(
            type=get_topic(type(event.decision)),
            data=data,
            tags=event.tags,
            event_id=event.event_id,
            metadata=event.metadata,
        )

    def to_tagged_event(self, event: DcbEvent) -> TaggedEvent[TDecision]:
        data = event.data
        if self.cipher:
            data = self.cipher.decrypt(data)
        if self.compressor:
            data = self.compressor.decompress(data)
        return TaggedEvent(
            tags=event.tags,
            decision=self.transcoder.decode(data, resolve_topic(event.type)),
            event_id=event.event_id,
            metadata=event.metadata,
        )
