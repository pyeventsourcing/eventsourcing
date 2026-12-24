from unittest import TestCase
from unittest.mock import Mock
from uuid import uuid4

from eventsourcing.errors import CancelledByUserError, ProgrammingError
from eventsourcing.persistence.streams import (
    AbstractApplicationRecorder,
    ListenNotifyApplicationRecorderSubscription,
    Notification,
)


class TestListNotifySubscriptionSubscription(TestCase):
    def test_listen_catches_error(self) -> None:

        mock_recorder = Mock(spec=AbstractApplicationRecorder)

        subscription = ListenNotifyApplicationRecorderSubscription(mock_recorder, 0)

        # self.assertIsInstance(subscription._thread_error, TypeError)

        with self.assertRaises(TypeError):
            next(subscription)

        with self.assertRaises(TypeError):
            next(subscription)

        subscription._thread_error = None

        with self.assertRaises(CancelledByUserError):
            next(subscription)

        subscription._notifications = [
            Notification(
                id=1,
                stream_id=str(uuid4()),
                stream_position=1,
                topic="",
                state=b"",
                event_id=uuid4(),
            ),
            Notification(
                id=2,
                stream_id=str(uuid4()),
                stream_position=1,
                topic="",
                state=b"",
                event_id=uuid4(),
            ),
            Notification(
                id=3,
                stream_id=str(uuid4()),
                stream_position=1,
                topic="",
                state=b"",
                event_id=uuid4(),
            ),
        ]
        subscription._notifications_index = 0

        subscription._has_been_stopped = False
        self.assertEqual(1, next(subscription).id)
        self.assertEqual(2, next(subscription).id)
        self.assertEqual(3, next(subscription).id)

        subscription.stop()

        with self.assertRaises(CancelledByUserError):
            next(subscription)

        subscription._notifications = [
            Notification(
                id=4,
                stream_id=str(uuid4()),
                stream_position=1,
                topic="",
                state=b"",
                event_id=uuid4(),
            ),
            Notification(
                id=5,
                stream_id=str(uuid4()),
                stream_position=1,
                topic="",
                state=b"",
                event_id=uuid4(),
            ),
            Notification(
                id=6,
                stream_id=str(uuid4()),
                stream_position=1,
                topic="",
                state=b"",
                event_id=uuid4(),
            ),
        ]
        subscription._notifications_index = 0
        subscription._thread_error = ValueError()
        subscription._has_been_stopped = True

        with self.assertRaises(ValueError):
            next(subscription)

        with self.assertRaises(ProgrammingError):
            subscription.__exit__(None, None, None)

        subscription.__enter__()
        with self.assertRaises(ProgrammingError):
            subscription.__enter__()

        subscription._has_been_stopped = False
        subscription._thread_error = None
        subscription._loop_on_pull()
        self.assertIsInstance(subscription._thread_error, TypeError)
        subscription._has_been_stopped = False
        subscription._thread_error = ValueError()
        subscription._loop_on_pull()
        self.assertIsInstance(subscription._thread_error, ValueError)
