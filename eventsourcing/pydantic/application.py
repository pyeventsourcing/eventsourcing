from __future__ import annotations

from typing import Any, override

import eventsourcing.application
import eventsourcing.projection
from eventsourcing.pydantic.immutable import Decision
from eventsourcing.pydantic.transcoder import Transcoder
from eventsourcing.types import EnvelopeProtocol


class WithTranscoder(eventsourcing.application.SupportsTranscoding[Decision]):
    """Mixin configuring a Pydantic `Transcoder`."""

    @override
    def construct_transcoder(self) -> Transcoder:
        return Transcoder()


class AggregatesApplication(
    WithTranscoder,
    eventsourcing.application.GenericAggregatesApplication[Decision],
):
    """
    Pydantic-backed event-sourced application for stream-based aggregates.
    """


class DownstreamAggregatesPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    eventsourcing.projection.GenericDownstreamAggregatesPolicy[
        TUpstreamEnvelope,
        Decision,
        AggregatesApplication,
    ],
):
    """
    Pydantic-backed event-processing policy for downstream aggregates.
    """

    application_class = AggregatesApplication


class DcbApplication(
    WithTranscoder, eventsourcing.application.GenericDcbApplication[Decision]
):
    """
    Pydantic-backed Dynamic Consistency Boundaries (DCB) application.
    """


class DownstreamDcbPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    eventsourcing.projection.GenericDownstreamDcbPolicy[
        TUpstreamEnvelope, Decision, DcbApplication
    ]
):
    """
    Pydantic-backed event-processing policy for downstream DCB applications.
    """

    application_class = DcbApplication
