from __future__ import annotations

from typing import override

from typing_extensions import TypeVar

import eventsourcing.application
import eventsourcing.projection
import eventsourcing.system
from eventsourcing.persistence.streams import ApplicationRecorder
from eventsourcing.pydantic.immutable import Decision
from eventsourcing.pydantic.transcoder import Transcoder


class WithTranscoder(eventsourcing.application.SupportsTranscoding[Decision]):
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
    WithTranscoder, eventsourcing.application.DcbApplication[Decision]
):
    pass


# Removed this in favour of inline type param with default when dropping Python 3.12.
TApplication = TypeVar("TApplication", bound=DcbApplication, default=DcbApplication)


class DcbReadModelPolicy(
    eventsourcing.projection.DcbReadModelPolicy[Decision, TApplication]
):
    dcb_application_class = DcbApplication
