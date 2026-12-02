from __future__ import annotations

from typing import override

from eventsourcing.dcb.popo import POPODcbRecorder
from eventsourcing.tests.dcb import DcbRecorderTestCase


class TestPopoDcbRecorder(DcbRecorderTestCase[POPODcbRecorder]):
    @override
    def setUp(self) -> None:
        self.recorder = POPODcbRecorder()


del DcbRecorderTestCase
