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


class AggregatesReadModelPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    eventsourcing.projection.AggregatesReadModelPolicy[
        TUpstreamEnvelope,
        Decision,
        AggregatesApplication,
    ],
):
    """
    Pydantic-backed read-model policy for stream-based upstream events.
    """

    application_class = AggregatesApplication


class DcbApplication(
    WithTranscoder, eventsourcing.application.GenericDcbApplication[Decision]
):
    """
    Pydantic-backed Dynamic Consistency Boundaries (DCB) application.
    """


class DcbReadModelPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    eventsourcing.projection.DcbReadModelPolicy[
        TUpstreamEnvelope, Decision, DcbApplication
    ]
):
    """
    Pydantic-backed read-model policy for DCB upstream events.
    """

    application_class = DcbApplication
