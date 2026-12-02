from __future__ import annotations

from typing import override

import eventsourcing.application
import eventsourcing.dcb.application
import eventsourcing.projection
import eventsourcing.system
from eventsourcing.application import SupportsTranscoding
from eventsourcing.persistence.streams import ApplicationRecorder
from eventsourcing.pydantic.immutable import Decision
from eventsourcing.pydantic.transcoder import Transcoder


class WithTranscoder(SupportsTranscoding[Decision]):
    @override
    def construct_transcoder(self) -> Transcoder:
        return Transcoder()


class AggregatesApplication(
    WithTranscoder,
    eventsourcing.application.AggregatesApplication[ApplicationRecorder, Decision],
):
    pass


class AggregatesApplicationPolicy[TUpstreamDecision](
    WithTranscoder,
    eventsourcing.projection.AggregatesApplicationPolicy[TUpstreamDecision, Decision],
):
    pass


class ProcessApplication(
    WithTranscoder, eventsourcing.system.ProcessApplication[Decision]
):
    pass


class DcbApplication(
    WithTranscoder, eventsourcing.dcb.application.DcbApplication[Decision]
):
    pass


class DcbApplicationPolicy[TUpstreamDecision](
    WithTranscoder,
    eventsourcing.projection.DcbApplicationPolicy[TUpstreamDecision, Decision],
):
    pass
