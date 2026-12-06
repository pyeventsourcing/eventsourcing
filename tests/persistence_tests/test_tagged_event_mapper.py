from unittest import TestCase

from eventsourcing.domain import Tagged
from eventsourcing.msgspec import Decision, Transcoder
from eventsourcing.persistence.dcb import TaggedDecisionMapper


class StudentRegistered(Decision):
    name: str
    max_courses: int


class TestTaggedDecisionMapper(TestCase):
    def test_mapper(self) -> None:
        mapper = TaggedDecisionMapper[Decision](Transcoder())

        event = Tagged[StudentRegistered](
            tags=["student-1"],
            decision=StudentRegistered(
                name="Sara",
                max_courses=2,
            ),
        )

        dcb_event = mapper.to_storage(event)

        self.assertTrue(dcb_event.type.endswith("StudentRegistered"), dcb_event.type)
        self.assertTrue(dcb_event.tags, dcb_event.type)

        copy = mapper.to_domain(dcb_event)
        assert isinstance(copy, Tagged)  # for mypy
        assert isinstance(copy.decision, StudentRegistered)  # for mypy

        self.assertEqual(copy.tags, event.tags)
        self.assertEqual(copy.decision.name, event.decision.name)
        self.assertEqual(copy.decision.max_courses, event.decision.max_courses)
