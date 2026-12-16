from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.case import TestCase

from eventsourcing.application import ProcessingEvent
from eventsourcing.decorator import triggers
from eventsourcing.persistence.common import TrackingInfo
from eventsourcing.pydantic import Aggregate, Decision
from eventsourcing.tests.bank_account_aggregate_with_pydantic import (
    BankAccountAggregateWithPydantic,
)

if TYPE_CHECKING:
    from eventsourcing.types import StreamedProtocol


def policy(
    envelope: StreamedProtocol[Decision],
    processing_event: ProcessingEvent[Decision],
) -> None:
    match envelope.decision:
        case BankAccountAggregateWithPydantic.Opened(
            email_address=email_address, full_name=full_name
        ):
            notification = EmailNotification(
                to=email_address.address,
                subject="Your New Account",
                message=f"Dear {full_name}",
            )
            processing_event.save(notification)


class TestProcessingPolicy(TestCase):
    def test_policy(self) -> None:
        # Open an account.
        account = BankAccountAggregateWithPydantic.open(
            full_name="Alice",
            email_address="alice@example.com",
        )
        events = account.collect_triggered_events()
        created_event = events[0]

        processing_event = ProcessingEvent[Decision](
            tracking=TrackingInfo(
                context_name="upstream_app",
                position=5,
            )
        )

        policy(created_event, processing_event)

        self.assertEqual(len(processing_event.events), 1)
        self.assertIsInstance(
            processing_event.events[0].decision,
            EmailNotification.Created,
        )


class EmailNotification(Aggregate):
    class Created(Decision):
        to: str
        subject: str
        message: str

    @triggers(Created)
    def __init__(self, to: str, subject: str, message: str) -> None:
        self.to = to
        self.subject = subject
        self.message = message
