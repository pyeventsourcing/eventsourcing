from __future__ import annotations

from typing import TYPE_CHECKING, cast, override

from eventsourcing.persistence.common import Recorder
from eventsourcing.pydantic import Decision, ProcessApplication
from examples.contentmanagement.domainmodel import Page
from examples.contentmanagement.utils import apply_diff
from examples.ftscontentmanagement.persistence import FtsRecorder, PageInfo

if TYPE_CHECKING:
    from eventsourcing.application import ProcessingEvent
    from eventsourcing.types import StreamEventProtocol


class FtsProcess(ProcessApplication):
    # env: ClassVar[dict[str, str]] = {
    #     "COMPRESSOR_TOPIC": "gzip",
    # }

    @override
    def policy(
        self,
        envelope: StreamEventProtocol[Decision],
        processing_event: ProcessingEvent[Decision],
    ) -> None:
        match envelope.decision:
            case Page.Created(title=title, slug=slug, body=body):
                processing_event.collect_events(
                    insert_pages=[
                        PageInfo(
                            id=envelope.stream_id,
                            title=title,
                            slug=slug,
                            body=body,
                        )
                    ]
                )
            case Page.BodyUpdated(diff=diff):
                recorder = cast(FtsRecorder, cast(Recorder, self.recorder))
                page = recorder.select_page(envelope.stream_id)
                page_body = apply_diff(page.body, diff)
                processing_event.collect_events(
                    update_pages=[
                        PageInfo(
                            id=envelope.stream_id,
                            slug=page.slug,
                            title=page.title,
                            body=page_body,
                        )
                    ]
                )

    def search(self, query: str) -> list[str]:
        recorder = cast(FtsRecorder, cast(Recorder, self.recorder))
        return recorder.search_pages(query)
