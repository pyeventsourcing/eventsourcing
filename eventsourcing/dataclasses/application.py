from __future__ import annotations

from typing import Any, override

import eventsourcing.application
import eventsourcing.projection
from eventsourcing.dataclasses.immutable import Decision
from eventsourcing.dataclasses.transcoder import Transcoder
from eventsourcing.persistence.streams import AbstractProcessRecorder
from eventsourcing.types import EnvelopeProtocol


class WithTranscoder(eventsourcing.application.SupportsTranscoding[Decision]):
    @override
    def construct_transcoder(self) -> Transcoder:
        return Transcoder()


class AggregatesApplication(
    WithTranscoder,
    eventsourcing.application.GenericAggregatesApplication[
        AbstractProcessRecorder, Decision
    ],
):
    pass


class AggregatesReadModelPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    WithTranscoder,
    eventsourcing.projection.AggregatesReadModelPolicy[
        TUpstreamEnvelope, Decision, AggregatesApplication
    ],
):
    application_class = AggregatesApplication


class DcbApplication(
    WithTranscoder, eventsourcing.application.GenericDcbApplication[Decision]
):
    pass


class DcbReadModelPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    eventsourcing.projection.DcbReadModelPolicy[
        TUpstreamEnvelope, Decision, DcbApplication
    ]
):
    application_class = DcbApplication
