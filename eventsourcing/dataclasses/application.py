from __future__ import annotations

from typing import Any, override

import eventsourcing.application
import eventsourcing.projection
from eventsourcing.dataclasses.immutable import Decision
from eventsourcing.dataclasses.transcoder import Transcoder
from eventsourcing.types import EnvelopeProtocol


class WithTranscoder(eventsourcing.application.SupportsTranscoding[Decision]):
    """Mixin configuring a Python dataclass `Transcoder`."""

    @override
    def construct_transcoder(self) -> Transcoder:
        return Transcoder()


class AggregatesApplication(
    WithTranscoder,
    eventsourcing.application.GenericAggregatesApplication[Decision],
):
    """
    Python dataclass-backed event-sourced application for stream-based aggregates.
    """


class AggregatesReadModelPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    eventsourcing.projection.AggregatesReadModelPolicy[
        TUpstreamEnvelope, Decision, AggregatesApplication
    ],
):
    """
    Python dataclass-backed read-model policy for stream-based upstream events.
    """

    application_class = AggregatesApplication


class DcbApplication(
    WithTranscoder, eventsourcing.application.GenericDcbApplication[Decision]
):
    """
    Python dataclass-backed Dynamic Consistency Boundaries (DCB) application.
    """


class DcbReadModelPolicy[TUpstreamEnvelope: EnvelopeProtocol[Any]](
    eventsourcing.projection.DcbReadModelPolicy[
        TUpstreamEnvelope, Decision, DcbApplication
    ]
):
    """
    Python dataclass-backed read-model policy for DCB upstream events.
    """

    application_class = DcbApplication
