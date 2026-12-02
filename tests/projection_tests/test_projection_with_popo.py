from __future__ import annotations

import sys
from typing import TYPE_CHECKING, ClassVar, override
from unittest import skipIf

from eventsourcing.msgspec.transcoder import Transcoder
from eventsourcing.persistence.streams import StreamEventMapper
from eventsourcing.popo import POPOTrackingRecorder
from eventsourcing.tests.projection import (
    AggregatesToAggregatesTestCase,
    AggregatesToReadModelTestCase,
    DcbToDcbTestCase,
    DcbToReadModelTestCase,
    StudentAnalyticsReadModel,
    StudentAnalyticsReadModelTestCase,
)
from eventsourcing.utils import get_topic

if TYPE_CHECKING:
    from eventsourcing.persistence.common import Tracking


class StudentAnalyticsReadModelWithPOPO(
    POPOTrackingRecorder, StudentAnalyticsReadModel
):
    def __init__(self) -> None:
        super().__init__()
        self._created_event_counter = 0
        self._subsequent_event_counter = 0

    @override
    def get_student_registered_counter(self) -> int:
        return self._created_event_counter

    @override
    def get_student_name_changed_counter(self) -> int:
        return self._subsequent_event_counter

    @override
    def incr_student_registered_counter(self, tracking: Tracking) -> None:
        with self._database_lock:
            self._assert_tracking_uniqueness(tracking)
            self._insert_tracking(tracking)
            self._created_event_counter += 1

    @override
    def incr_student_name_changed_counter(self, tracking: Tracking) -> None:
        with self._database_lock:
            self._assert_tracking_uniqueness(tracking)
            self._insert_tracking(tracking)
            self._subsequent_event_counter += 1


class TestStudentAnalyticsReadModelWithPOPO(StudentAnalyticsReadModelTestCase):
    @override
    def construct_read_model(self) -> StudentAnalyticsReadModel:
        return StudentAnalyticsReadModelWithPOPO()


class TestAggregatesToReadModelWithPOPO(
    AggregatesToReadModelTestCase[StudentAnalyticsReadModelWithPOPO]
):
    env: ClassVar[dict[str, str]] = {
        "MAPPER_TOPIC": get_topic(StreamEventMapper),
        "TRANSCODER_TOPIC": get_topic(Transcoder),
    }
    read_model_class = StudentAnalyticsReadModelWithPOPO


# TODO: Figure out actually what is causing segmentation violations with Python3.13.
#  - is happening in this test when whole test suite is run, but not when run alone
#  - was happening when run alone when DcbSpannerThrown has no attributes
#  - maybe something to do with deepcopy() in InMemoryRecorder?
@skipIf(sys.version_info[0:2] == (3, 13), "Weird occasional segmentation violation")
class TestDcbToReadModelWithPOPO(DcbToReadModelTestCase):
    read_model_class: type[StudentAnalyticsReadModel] = (
        StudentAnalyticsReadModelWithPOPO
    )


class TestAggregatesToAggregatesWithPOPO(AggregatesToAggregatesTestCase):
    env: ClassVar[dict[str, str]] = {
        "PERSISTENCE_MODULE": "eventsourcing.popo",
    }


class TestDcbToDcbWithPOPO(DcbToDcbTestCase):
    pass


del AggregatesToAggregatesTestCase
del DcbToDcbTestCase
del DcbToReadModelTestCase
del AggregatesToReadModelTestCase
del StudentAnalyticsReadModelTestCase
