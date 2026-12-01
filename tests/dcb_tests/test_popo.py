from __future__ import annotations

from typing import override

from eventsourcing.dcb.popo import POPODcbRecorder
from eventsourcing.dcb.tests import DcbRecorderTestCase


class TestPopoDcbRecorder(DcbRecorderTestCase[POPODcbRecorder]):
    @override
    def setUp(self) -> None:
        self.recorder = POPODcbRecorder()
