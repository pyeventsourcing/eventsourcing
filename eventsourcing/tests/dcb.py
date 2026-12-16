from __future__ import annotations

import json
import threading
from typing import Any, override
from unittest import TestCase
from uuid import uuid4

from eventsourcing.errors import CancelledByUserError, IntegrityError
from eventsourcing.persistence.common import TrackingInfo
from eventsourcing.persistence.dcb import (
    AbstractDcbRecorder,
    AbstractDcbSubscription,
    DcbAppendCondition,
    DcbEvent,
    DcbQuery,
    DcbQueryItem,
    DcbSequencedEvent,
)
from eventsourcing.popo import POPODcbRecorder


class TestDcbRecorder(TestCase):
    @override
    def setUp(self) -> None:
        super().setUp()
        self.recorder = self.construct_recorder()

    def construct_recorder(self) -> AbstractDcbRecorder:
        return POPODcbRecorder()

    def test_append_read(self) -> None:
        initial_position = self.recorder.head() or 0

        # Read all on empty (or after initial_position), expect no results.
        read_response = self.recorder.read(after=initial_position or None)
        result = list(read_response)
        self.assertEqual(0, len(result))
        if initial_position == 0:
            self.assertIsNone(read_response.head)
            self.assertEqual(read_response.head, self.recorder.head())

        # Empty unconditional append returns 0 and does not advance head.
        self.assertEqual(0, self.recorder.append(events=[]))
        self.assertEqual(
            initial_position or None,
            self.recorder.head(),
        )

        # Append one event.
        event1 = DcbEvent(
            type="type1",
            data=b"data1",
            tags=["tagX"],
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )
        position = self.recorder.append(events=[event1])
        self.assertEqual(1 + initial_position, position)

        # Read all, expect one event.
        read_response = self.recorder.read(after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(event1.data, result[0].event.data)
        self.assertEqual(event1.tags, result[0].event.tags)
        self.assertEqual(event1.metadata, result[0].event.metadata)
        if initial_position == 0:
            self.assertEqual(1, read_response.head)
            self.assertEqual(read_response.head, self.recorder.head())

        # Read all after 1, expect no events and head=None.
        read_response = self.recorder.read(after=1 + initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertIsNone(read_response.head)

        # Read all limit 1, expect one event.
        read_response = self.recorder.read(after=initial_position, limit=1)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        if initial_position == 0:
            self.assertEqual(1, read_response.head)

        # Read all limit 0, expect no events and head=None.
        read_response = self.recorder.read(limit=0)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertIsNone(read_response.head)

        # Read events with type1, expect 1 event.
        query_type1 = DcbQuery(items=[DcbQueryItem(types=["type1"])])
        read_response = self.recorder.read(query_type1, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)

        # Read events with type2, expect no events.
        query_type2 = DcbQuery(items=[DcbQueryItem(types=["type2"])])
        read_response = self.recorder.read(query_type2, after=initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))

        # Read events with tagX, expect one event.
        query_tag_x = DcbQuery(items=[DcbQueryItem(tags=["tagX"])])
        read_response = self.recorder.read(query_tag_x, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)

        # Read events with tagY, expect no events.
        query_tag_y = DcbQuery(items=[DcbQueryItem(tags=["tagY"])])
        read_response = self.recorder.read(query=query_tag_y, after=initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))

        # Read events with type1 and tagX, expect one event.
        query_type1_tag_x = DcbQuery(
            items=[DcbQueryItem(types=["type1"], tags=["tagX"])]
        )
        read_response = self.recorder.read(query_type1_tag_x, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))

        # Read events with type1 and tagY, expect no events.
        query_type1_tag_y = DcbQuery(
            items=[DcbQueryItem(types=["type1"], tags=["tagY"])]
        )
        read_response = self.recorder.read(query_type1_tag_y, after=initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))

        # Read events with type2 and tagX, expect no events.
        query_type2_tag_x = DcbQuery(
            items=[DcbQueryItem(types=["type2"], tags=["tagX"])]
        )
        read_response = self.recorder.read(query_type2_tag_x, after=initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))

        # Append two more events.
        event2 = DcbEvent(
            type="type2",
            data=b"data2",
            tags=["tagA", "tagB"],
            event_id=uuid4(),
            metadata={},
        )
        event3 = DcbEvent(
            type="type3",
            data=b"data3",
            tags=["tagA", "tagC"],
            event_id=uuid4(),
            metadata={},
        )
        position = self.recorder.append(events=[event2, event3])
        self.assertEqual(3 + initial_position, position)

        # Read all, expect 3 events (in ascending order).
        read_response = self.recorder.read(after=initial_position)
        result = list(read_response)
        self.assertEqual(
            [event1.event_id, event2.event_id, event3.event_id],
            [r.event.event_id for r in result],
        )
        if initial_position == 0:
            self.assertEqual(3, read_response.head)

        # Read all after 1, expect two events and head=None.
        read_response = self.recorder.read(after=1 + initial_position)
        result = list(read_response)
        self.assertEqual(
            [event2.event_id, event3.event_id],
            [r.event.event_id for r in result],
        )
        self.assertIsNone(read_response.head)

        # Read all after 2, expect one event and head=None.
        read_response = self.recorder.read(after=2 + initial_position)
        result = list(read_response)
        self.assertEqual([event3.event_id], [r.event.event_id for r in result])
        self.assertIsNone(read_response.head)

        # Read all after 1, limit 1, expect one event and head=None.
        read_response = self.recorder.read(after=1 + initial_position, limit=1)
        result = list(read_response)
        self.assertEqual([event2.event_id], [r.event.event_id for r in result])
        self.assertIsNone(read_response.head)

        # Read type1 / tagX / type1+tagX after 1, expect no events and head=None.
        for q in (query_type1, query_tag_x, query_type1_tag_x):
            read_response = self.recorder.read(q, after=1 + initial_position)
            self.assertEqual(0, len(list(read_response)))
            self.assertIsNone(read_response.head)

        # Read events with tagA, expect two events.
        query_tag_a = DcbQuery(items=[DcbQueryItem(tags=["tagA"])])
        read_response = self.recorder.read(query_tag_a, after=initial_position)
        result = list(read_response)
        self.assertEqual(
            [event2.event_id, event3.event_id],
            [r.event.event_id for r in result],
        )

        # Read events with tagA and tagB, expect one event.
        query_tag_a_and_b = DcbQuery(items=[DcbQueryItem(tags=["tagA", "tagB"])])
        read_response = self.recorder.read(query_tag_a_and_b, after=initial_position)
        result = list(read_response)
        self.assertEqual([event2.event_id], [r.event.event_id for r in result])

        # Read events with tagB or tagC, expect two events.
        query_tag_b_or_c = DcbQuery(
            items=[DcbQueryItem(tags=["tagB"]), DcbQueryItem(tags=["tagC"])]
        )
        read_response = self.recorder.read(query_tag_b_or_c, after=initial_position)
        result = list(read_response)
        self.assertEqual(
            [event2.event_id, event3.event_id],
            [r.event.event_id for r in result],
        )

        # Read events with tagX or tagY, expect one event.
        query_tag_x_or_y = DcbQuery(
            items=[DcbQueryItem(tags=["tagX"]), DcbQueryItem(tags=["tagY"])]
        )
        read_response = self.recorder.read(query_tag_x_or_y, after=initial_position)
        result = list(read_response)
        self.assertEqual([event1.event_id], [r.event.event_id for r in result])

        # Read events with type2 and tagA (from start vs after 2).
        query_type2_tag_a = DcbQuery(
            items=[DcbQueryItem(types=["type2"], tags=["tagA"])]
        )
        read_response = self.recorder.read(query_type2_tag_a, after=initial_position)
        self.assertEqual([event2.event_id], [r.event.event_id for r in read_response])
        read_response = self.recorder.read(
            query_type2_tag_a, after=2 + initial_position
        )
        self.assertEqual(0, len(list(read_response)))
        self.assertIsNone(read_response.head)

        # Read events with (type2 & tagB) OR (type3 & tagC), regardless of item order.
        query_type2_tag_b_or_type3_tagc = DcbQuery(
            items=[
                DcbQueryItem(types=["type2"], tags=["tagB"]),
                DcbQueryItem(types=["type3"], tags=["tagC"]),
            ]
        )
        query_type3_tag_c_or_type2_tag_b = DcbQuery(
            items=[
                DcbQueryItem(types=["type3"], tags=["tagC"]),
                DcbQueryItem(types=["type2"], tags=["tagB"]),
            ]
        )
        for q in (query_type2_tag_b_or_type3_tagc, query_type3_tag_c_or_type2_tag_b):
            read_response = self.recorder.read(q, after=initial_position)
            self.assertEqual(
                [event2.event_id, event3.event_id],
                [r.event.event_id for r in read_response],
            )

        # Read backwards from end, expect 3 events in descending order.
        read_response = self.recorder.read(backwards=True)
        result = list(read_response)
        self.assertEqual(
            [event3.event_id, event2.event_id, event1.event_id],
            [r.event.event_id for r in result[:3]],
        )
        self.assertEqual(3 + initial_position, read_response.head)

        # Read backwards from end, limit 1, expect 1 event and head=None.
        read_response = self.recorder.read(backwards=True, limit=1)
        result = list(read_response)
        self.assertEqual([event3.event_id], [r.event.event_id for r in result])
        self.assertIsNone(read_response.head)

        # Read backwards from one before end, expect 2 events when initial_position==0.
        read_response = self.recorder.read(backwards=True, after=position)
        result = list(read_response)
        self.assertEqual(
            [event2.event_id, event1.event_id],
            [r.event.event_id for r in result[:2]],
        )
        self.assertEqual(position - 1, read_response.head)

        # Read backwards from two before end, expect event1.
        read_response = self.recorder.read(backwards=True, after=position - 1)
        result = list(read_response)
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(position - 2, read_response.head)

        # Append must fail if recorded events match condition.
        event4 = DcbEvent(type="type4", data=b"data4", event_id=uuid4(), metadata={})
        new = [event4]

        failing_conditions = [
            DcbAppendCondition(),
            DcbAppendCondition(after=1 + initial_position),
            DcbAppendCondition(query_type1),
            DcbAppendCondition(query_type2, after=1 + initial_position),
            DcbAppendCondition(query_tag_x),
            DcbAppendCondition(query_tag_a, after=1 + initial_position),
            DcbAppendCondition(query_type1_tag_x),
            DcbAppendCondition(query_type2_tag_a, after=1 + initial_position),
            DcbAppendCondition(query_tag_a_and_b),
            DcbAppendCondition(query_tag_b_or_c),
            DcbAppendCondition(query_tag_x_or_y),
            DcbAppendCondition(query_type2_tag_b_or_type3_tagc),
        ]
        for cond in failing_conditions:
            with self.assertRaises(IntegrityError):
                self.recorder.append(new, cond)

        # Unconditional and non-conflicting conditional appends succeed.
        self.recorder.append(new)
        query_type_n = DcbQuery(items=[DcbQueryItem(types=["typeN"])])
        self.recorder.append(new, DcbAppendCondition(query_type_n))
        self.recorder.append(new, DcbAppendCondition(query_tag_y))
        self.recorder.append(
            new, DcbAppendCondition(query_type1, after=1 + initial_position)
        )
        self.recorder.append(
            new, DcbAppendCondition(query_tag_x, after=1 + initial_position)
        )
        self.recorder.append(
            new, DcbAppendCondition(query_type1_tag_x, after=1 + initial_position)
        )

        # Course subscription consistency boundaries.
        before_course_pos = 3 + initial_position
        student_id = f"student1-{uuid4()}"
        course_id = f"course1-{uuid4()}"
        student_registered = DcbEvent(
            type="StudentRegistered",
            data=json.dumps({"name": "Student1", "max_courses": 10}).encode(),
            tags=[student_id],
            event_id=uuid4(),
            metadata={},
        )
        course_registered = DcbEvent(
            type="CourseRegistered",
            data=json.dumps({"name": "Course1", "places": 10}).encode(),
            tags=[course_id],
            event_id=uuid4(),
            metadata={},
        )
        student_joined_course = DcbEvent(
            type="StudentJoinedCourse",
            data=json.dumps(
                {"student_id": student_id, "course_id": course_id}
            ).encode(),
            tags=[course_id, student_id],
            event_id=uuid4(),
            metadata={},
        )

        self.recorder.append(
            events=[student_registered],
            condition=DcbAppendCondition(
                fail_if_events_match=DcbQuery(
                    items=[
                        DcbQueryItem(
                            tags=student_registered.tags, types=["StudentRegistered"]
                        )
                    ]
                ),
                after=before_course_pos,
            ),
        )
        self.recorder.append(
            events=[course_registered],
            condition=DcbAppendCondition(
                fail_if_events_match=DcbQuery(
                    items=[DcbQueryItem(tags=course_registered.tags)]
                ),
                after=before_course_pos,
            ),
        )
        final_pos = self.recorder.append(
            events=[student_joined_course],
            condition=DcbAppendCondition(
                fail_if_events_match=DcbQuery(
                    items=[DcbQueryItem(tags=student_joined_course.tags)]
                ),
                after=before_course_pos,
            ),
        )

        consistency_boundary = DcbQuery(
            items=[
                DcbQueryItem(
                    types=["StudentRegistered", "StudentJoinedCourse"],
                    tags=[student_id],
                ),
                DcbQueryItem(
                    types=["CourseRegistered", "StudentJoinedCourse"],
                    tags=[course_id],
                ),
            ]
        )
        # Note: student_joined_course matches BOTH QueryItems; must appear once!
        read_response = self.recorder.read(
            query=consistency_boundary,
            after=initial_position,
        )
        boundary_events = list(read_response)
        self.assertEqual(
            [
                student_registered.event_id,
                course_registered.event_id,
                student_joined_course.event_id,
            ],
            [e.event.event_id for e in boundary_events],
        )
        if initial_position == 0:
            self.assertEqual(final_pos, read_response.head)

    def test_full_dcb_query_shapes_forward_and_backward(self) -> None:
        """
        Covers untagged multi-type, mixed tagged+untagged,
        wildcard items, and duplicate tags.
        """
        e1 = DcbEvent(type="TypeA", data=b"1", tags=["t1"], event_id=uuid4())
        e2 = DcbEvent(type="TypeB", data=b"2", tags=["t1", "t2"], event_id=uuid4())
        e3 = DcbEvent(type="TypeC", data=b"3", tags=[], event_id=uuid4())
        e4 = DcbEvent(
            type="TypeD",
            data=b"4",
            # Duplicate tag on event must round-trip
            # verbatim without duplicating rows on read.
            tags=["t2", "t3", "t2"],
            event_id=uuid4(),
        )
        self.recorder.append([e1, e2, e3, e4])

        # 1. Single untagged item with multiple types (Path 2)
        q_multi_type = DcbQuery(items=[DcbQueryItem(types=["TypeA", "TypeC"])])
        self.assertEqual(
            [e1.event_id, e3.event_id],
            [r.event.event_id for r in self.recorder.read(q_multi_type)],
        )
        self.assertEqual(
            [e3.event_id, e1.event_id],
            [
                r.event.event_id
                for r in self.recorder.read(q_multi_type, backwards=True)
            ],
        )
        self.assertEqual(
            [e3.event_id],
            [
                r.event.event_id
                for r in self.recorder.read(q_multi_type, backwards=True, limit=1)
            ],
        )

        # 2. Multiple untagged items with overlapping types (Path 2 deduplication)
        q_multi_type_items = DcbQuery(
            items=[
                DcbQueryItem(types=["TypeA", "TypeB"]),
                DcbQueryItem(types=["TypeB", "TypeD"]),
            ]
        )
        self.assertEqual(
            [e1.event_id, e2.event_id, e4.event_id],
            [r.event.event_id for r in self.recorder.read(q_multi_type_items)],
        )
        self.assertEqual(
            [e4.event_id, e2.event_id, e1.event_id],
            [
                r.event.event_id
                for r in self.recorder.read(q_multi_type_items, backwards=True)
            ],
        )

        # 3. Single tag fast-path backwards + pagination (Path 3)
        q_single_tag = DcbQuery(items=[DcbQueryItem(tags=["t2"])])
        desc_t2 = list(self.recorder.read(q_single_tag, backwards=True))
        self.assertEqual(
            [e4.event_id, e2.event_id], [r.event.event_id for r in desc_t2]
        )
        # Verify duplicate tags on e4 round-tripped intact and only produced 1 row:
        self.assertEqual(["t2", "t3", "t2"], desc_t2[0].event.tags)
        # Paginate backwards from e4's position:
        page2 = list(
            self.recorder.read(q_single_tag, backwards=True, after=desc_t2[0].position)
        )
        self.assertEqual([e2.event_id], [r.event.event_id for r in page2])

        # 4. Mixed tagged item + untagged type-only item (Path 4 UNION)
        q_mixed = DcbQuery(
            items=[
                DcbQueryItem(tags=["t1", "t2"]),  # matches e2
                DcbQueryItem(types=["TypeC"]),  # matches e3 (which has no tags!)
            ]
        )
        self.assertEqual(
            [e2.event_id, e3.event_id],
            [r.event.event_id for r in self.recorder.read(q_mixed)],
        )
        self.assertEqual(
            [e3.event_id, e2.event_id],
            [r.event.event_id for r in self.recorder.read(q_mixed, backwards=True)],
        )
        # Mixed query in DcbAppendCondition (both conflict and non-conflict):
        with self.assertRaises(IntegrityError):
            self.recorder.append(
                [DcbEvent(type="TypeE", data=b"5", event_id=uuid4())],
                DcbAppendCondition(
                    fail_if_events_match=q_mixed, after=2
                ),  # e3 at pos 3!
            )
        pos5 = self.recorder.append(
            [DcbEvent(type="TypeE", data=b"5", event_id=uuid4())],
            DcbAppendCondition(fail_if_events_match=q_mixed, after=3),
        )
        self.assertEqual(5, pos5)

        # 5. Wildcard DcbQueryItem() alongside specific item matches ALL events (Path 1)
        q_wildcard = DcbQuery(
            items=[
                DcbQueryItem(tags=["nonexistent"]),
                DcbQueryItem(),  # empty types and empty tags = wildcard
            ]
        )
        self.assertEqual(5, len(list(self.recorder.read(q_wildcard))))
        self.assertEqual(5, len(list(self.recorder.read(q_wildcard, backwards=True))))
        with self.assertRaises(IntegrityError):
            self.recorder.append(
                [DcbEvent(type="TypeF", data=b"6", event_id=uuid4())],
                DcbAppendCondition(fail_if_events_match=q_wildcard, after=4),
            )

        # 6. Duplicate tags inside DcbQueryItem must still match!
        q_dup_tags = DcbQuery(items=[DcbQueryItem(tags=["t1", "t1", "t2"])])
        self.assertEqual(
            [e2.event_id],
            [r.event.event_id for r in self.recorder.read(q_dup_tags)],
        )
        with self.assertRaises(IntegrityError):
            self.recorder.append(
                [DcbEvent(type="TypeF", data=b"6", event_id=uuid4())],
                DcbAppendCondition(fail_if_events_match=q_dup_tags),
            )

    def test_head_semantics_matrix(self) -> None:
        """
        Exhaustively tests UmaDB calc_read_response_head
        rules on empty and populated store.
        """
        # --- Empty Store ---
        self.assertIsNone(self.recorder.read().head)
        self.assertIsNone(self.recorder.read(after=0).head)
        self.assertIsNone(self.recorder.read(after=1).head)
        self.assertIsNone(self.recorder.read(limit=5).head)
        self.assertIsNone(self.recorder.read(backwards=True).head)
        self.assertIsNone(self.recorder.read(backwards=True, limit=1).head)
        self.assertIsNone(self.recorder.read(backwards=True, after=5).head)
        self.assertIsNone(self.recorder.read(backwards=True, after=5, limit=1).head)

        # Populate 4 events at positions 1, 2, 3, 4
        events = [
            DcbEvent(type="T1", data=b"1", tags=["odd"], event_id=uuid4()),
            DcbEvent(type="T2", data=b"2", tags=["even"], event_id=uuid4()),
            DcbEvent(type="T1", data=b"3", tags=["odd"], event_id=uuid4()),
            DcbEvent(type="T2", data=b"4", tags=["even"], event_id=uuid4()),
        ]
        self.recorder.append(events)
        q_odd = DcbQuery(items=[DcbQueryItem(tags=["odd"])])  # matches pos 1 and 3
        q_none = DcbQuery(items=[DcbQueryItem(tags=["missing"])])

        # --- Forwards ---
        # Unbounded from start (after=None or after=0):
        # - head is last_committed_position (4)
        self.assertEqual(4, self.recorder.read(q_odd).head)
        self.assertEqual(4, self.recorder.read(q_odd, after=0).head)
        self.assertEqual(4, self.recorder.read(q_none).head)

        # Limited from start: head is last_event_position (NOT global max_id!)
        resp_limit_1 = self.recorder.read(q_odd, limit=1)
        self.assertEqual(1, len(list(resp_limit_1)))
        self.assertEqual(1, resp_limit_1.head)

        resp_limit_2 = self.recorder.read(q_odd, limit=2)
        self.assertEqual(2, len(list(resp_limit_2)))
        self.assertEqual(
            3, resp_limit_2.head
        )  # matched pos 1 & 3, even though pos 4 exists!

        resp_none_limit = self.recorder.read(q_none, limit=5)
        self.assertIsNone(resp_none_limit.head)

        # Missed the beginning (after >= 1): head is ALWAYS None
        self.assertIsNone(self.recorder.read(after=1).head)
        self.assertIsNone(self.recorder.read(after=1, limit=10).head)
        self.assertIsNone(self.recorder.read(after=10).head)

        # --- Backwards ---
        # Unbounded from end (after=None, limit=None):
        # - head is last_committed_position (4)
        self.assertEqual(4, self.recorder.read(q_odd, backwards=True).head)
        self.assertEqual(4, self.recorder.read(q_none, backwards=True).head)

        # Any limit when backwards: head is ALWAYS None
        self.assertIsNone(self.recorder.read(backwards=True, limit=10).head)
        self.assertIsNone(self.recorder.read(backwards=True, after=4, limit=10).head)

        # Unbounded backwards with `after`:
        # - head is min(max(0, after - 1), last_committed_position)
        self.assertEqual(4, self.recorder.read(backwards=True, after=100).head)
        self.assertEqual(4, self.recorder.read(backwards=True, after=5).head)
        self.assertEqual(2, self.recorder.read(q_odd, backwards=True, after=3).head)
        self.assertEqual(0, self.recorder.read(backwards=True, after=1).head)

    def test_append_atomicity_and_empty_events_with_condition(self) -> None:
        e1 = DcbEvent(type="T1", data=b"1", tags=["tag1"], event_id=uuid4())
        self.recorder.append([e1])

        failing_cond = DcbAppendCondition(
            fail_if_events_match=DcbQuery(items=[DcbQueryItem(tags=["tag1"])])
        )
        passing_cond = DcbAppendCondition(
            fail_if_events_match=DcbQuery(items=[DcbQueryItem(tags=["tag1"])]),
            after=1,
        )

        # 1. Empty events with failing condition MUST raise IntegrityError.
        with self.assertRaises(IntegrityError):
            self.recorder.append(events=[], condition=failing_cond)

        # 2. Empty events with passing condition returns 0.
        self.assertEqual(0, self.recorder.append(events=[], condition=passing_cond))

        # 3. Failing condition MUST roll back tracking insertion in the same append().
        with self.assertRaises(IntegrityError):
            self.recorder.append(
                events=[DcbEvent(type="T2", data=b"2", event_id=uuid4())],
                condition=failing_cond,
                tracking=TrackingInfo(context_name="atomic-ctx", position=1),
            )
        self.assertIsNone(self.recorder.max_tracked_position("atomic-ctx"))

        # 4. Duplicate tracking MUST roll back event insertion in the same append().
        self.recorder.insert_tracking_info(
            TrackingInfo(context_name="atomic-ctx", position=1)
        )
        with self.assertRaises(IntegrityError):
            self.recorder.append(
                events=[DcbEvent(type="T2", data=b"2", event_id=uuid4())],
                condition=passing_cond,
                tracking=TrackingInfo(context_name="atomic-ctx", position=1),
            )
        self.assertEqual(1, self.recorder.head())

    def test_filtered_subscription(self) -> None:
        query = DcbQuery(items=[DcbQueryItem(tags=["watched"])])
        unwatched = DcbEvent(type="T", data=b"0", tags=["other"], event_id=uuid4())
        watched = DcbEvent(type="T", data=b"1", tags=["watched"], event_id=uuid4())

        with self.recorder.subscribe(query=query) as subscription:
            thread = EnsureSubscriptionBlockAndReceive(subscription)
            thread.has_blocked.wait()

            # Appending an unwatched event should not yield an item from subscription.
            self.recorder.append([unwatched])
            pos_watched = self.recorder.append([watched])

            self.assertTrue(thread.has_received.wait(timeout=2))
            assert thread.received_event is not None
            self.assertEqual(pos_watched, thread.received_event.position)
            self.assertEqual(watched.event_id, thread.received_event.event.event_id)

    def test_append_subscribe(self) -> None:
        initial_position = self.recorder.head() or 0
        # Append one event.
        event1 = DcbEvent(
            type="type1",
            data=b"data1",
            tags=["tagX"],
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )
        position1 = self.recorder.append(events=[event1])
        self.assertEqual(1, position1)

        # Start subscription.
        with self.recorder.subscribe(after=initial_position) as subscription:
            sequenced1 = next(subscription)
            self.assertEqual(position1, sequenced1.position)
            self.assertEqual(event1.event_id, sequenced1.event.event_id)
            self.assertEqual(event1.metadata, sequenced1.event.metadata)

            thread = EnsureSubscriptionBlockAndReceive(subscription)
            thread.has_blocked.wait()
            self.assertFalse(thread.has_received.wait(timeout=0.5))

            # Append one more event.
            event2 = DcbEvent(
                type="type1",
                data=b"data1",
                tags=["tagX"],
                event_id=uuid4(),
                metadata={},
            )
            position2 = self.recorder.append(events=[event2])
            self.assertEqual(2 + initial_position, position2)

            self.assertTrue(thread.has_received.wait(timeout=1))
            assert thread.received_event is not None  # for mypy
            self.assertEqual(position2, thread.received_event.position)

        with self.assertRaises(CancelledByUserError):
            next(subscription)

    def test_insert_tracking_info(self) -> None:
        max_tracked_position = self.recorder.max_tracked_position("some-context")
        self.assertIsNone(max_tracked_position)
        self.recorder.insert_tracking_info(
            TrackingInfo(context_name="some-context", position=2)
        )
        max_tracked_position = self.recorder.max_tracked_position("some-context")
        self.assertEqual(2, max_tracked_position)
        self.recorder.append(
            events=[],
            tracking=TrackingInfo(
                context_name="some-context",
                position=4,
            ),
        )
        max_tracked_position = self.recorder.max_tracked_position("some-context")
        self.assertEqual(4, max_tracked_position)


class EnsureSubscriptionBlockAndReceive(threading.Thread):
    def __init__(self, subscription: AbstractDcbSubscription[Any]):
        super().__init__()
        self.subscription = subscription
        self.has_blocked = threading.Event()
        self.has_received = threading.Event()
        self.received_event: DcbSequencedEvent | None = None
        self.start()

    @override
    def run(self) -> None:
        self.has_blocked.set()
        self.received_event = next(self.subscription)
        self.has_received.set()
