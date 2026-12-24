from unittest import TestCase
from uuid import uuid4

from eventsourcing.dataclasses import Decision
from eventsourcing.domain import (
    Streamed,
)
from eventsourcing.metadata import (
    clear_metadata,
    set_metadata,
)
from eventsourcing.persistence.streams import StreamEvent
from eventsourcing.tests.aggregates_application import BankAccountAggregatesWithPydantic


class TestEventMetadata(TestCase):
    def test_put_metadata_in_context(self) -> None:
        with (
            set_metadata({"user_id": "user-1"}),
            set_metadata({"correlation_id": "cor-1"}),
        ):
            event = Streamed(
                stream_id=str(uuid4()),
                stream_position=1,
                decision=Decision(),
            )
        self.assertEqual(event.metadata["user_id"], "user-1")
        self.assertEqual(event.metadata["correlation_id"], "cor-1")

    def test_set_metadata_in_context(self) -> None:
        # Use "recorded" metadata.
        with (
            set_metadata({"user_id": "user-1"}),
            clear_metadata(),
        ):
            event = Streamed(
                stream_id=str(uuid4()),
                stream_position=1,
                metadata={"user_id": "user-2"},
                decision=Decision(),
            )
        self.assertEqual(event.metadata, {"user_id": "user-2"})

        # There is no "recorded" metadata.
        with (
            set_metadata({"user_id": "user-1"}),
            clear_metadata(),
        ):
            event = Streamed(
                stream_id=str(uuid4()),
                stream_position=1,
                decision=Decision(),
            )
        self.assertEqual(event.metadata, {})

    def test_application_sets_metadata_when_getting_events(self) -> None:
        app = BankAccountAggregatesWithPydantic()
        # Metadata is set when events are triggered.
        with set_metadata({"user_id": "user-1"}):
            account_id = app.open_account("Phil", "phil@example.com")

        # Recorded metadata is returned.
        with set_metadata({"user_id": "user-2"}):
            events = app.events.get(account_id)
        for event in events:
            self.assertEqual(event.metadata, {"user_id": "user-1"})

        # Inject some legacy events recorded without metadata.
        stored_events = app.recorder.select_events(account_id)
        legacy_stored_events = []
        new_id = str(uuid4())
        for stored_event in stored_events:
            legacy_stored_event = StreamEvent(
                stream_id=new_id,
                stream_position=stored_event.stream_position,
                topic=stored_event.topic,
                state=stored_event.state,
                event_id=uuid4(),
            )
            legacy_stored_events.append(legacy_stored_event)
        app.recorder.insert_events(legacy_stored_events)

        with set_metadata({"user_id": "user-2"}):
            events = app.events.get(new_id)
        for event in events:
            self.assertEqual(event.metadata, {})
