from __future__ import annotations

from typing import override

import eventsourcing.application
import eventsourcing.projection
import eventsourcing.system
from eventsourcing.persistence.streams import ProcessRecorder
from eventsourcing.pydantic.immutable import Decision
from eventsourcing.pydantic.transcoder import Transcoder


class WithTranscoder(eventsourcing.application.SupportsTranscoding[Decision]):
    @override
    def construct_transcoder(self) -> Transcoder:
        return Transcoder()


class AggregatesApplication(
    WithTranscoder,
    eventsourcing.application.AggregatesApplication[ProcessRecorder, Decision],
):
    pass


class AggregatesReadModelPolicy[TUpstreamDecision](
    WithTranscoder,
    eventsourcing.projection.AggregatesReadModelPolicy[
        TUpstreamDecision, AggregatesApplication
    ],
):
    application_class = AggregatesApplication


class ProcessApplication(
    WithTranscoder, eventsourcing.system.ProcessApplication[Decision]
):
    pass


class DcbApplication(
    WithTranscoder, eventsourcing.application.DcbApplication[Decision]
):
    pass


class DcbReadModelPolicy(
    eventsourcing.projection.DcbReadModelPolicy[Decision, DcbApplication]
):
    application_class = DcbApplication
