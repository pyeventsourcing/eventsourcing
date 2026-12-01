from __future__ import annotations

import json
import threading
from typing import Any, override
from unittest import TestCase
from uuid import uuid4

from eventsourcing.dcb.api import (
    DcbAppendCondition,
    DcbEvent,
    DcbQuery,
    DcbQueryItem,
    DcbRecorder,
    DcbSequencedEvent,
    DcbSubscription,
)
from eventsourcing.persistence import IntegrityError, Tracking


class DcbRecorderTestCase[TRecorder: DcbRecorder](TestCase):
    recorder: TRecorder

    def test_append_read(self) -> None:
        initial_position = self.recorder.head() or 0

        # Read all, expect no results.
        read_response = self.recorder.read()
        result = list(read_response)
        self.assertEqual(0, len(list(result)))

        self.assertEqual(read_response.head, self.recorder.head())

        # Append one event.
        event1 = DcbEvent(
            type="type1",
            data=b"data1",
            tags=["tagX"],
            event_id=uuid4(),
            metadata={"correlation_id": str(uuid4())},
        )
        position = self.recorder.append(events=[event1])

        # Check the returned position is 1.
        self.assertEqual(1 + initial_position, position)

        # Read all, expect one event.
        read_response = self.recorder.read(after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(event1.data, result[0].event.data)
        self.assertEqual(event1.metadata, result[0].event.metadata)
        self.assertEqual(1 + initial_position, read_response.head)

        self.assertEqual(read_response.head, self.recorder.head())

        # Read all after 1, expect no events.
        read_response = self.recorder.read(after=1 + initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(None, read_response.head)

        # Read all limit 1, expect one event.
        read_response = self.recorder.read(after=initial_position, limit=1)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(event1.data, result[0].event.data)
        self.assertEqual(event1.metadata, result[0].event.metadata)
        self.assertEqual(1 + initial_position, read_response.head)

        # Read all limit 0, expect no events (and read_response.head is None).
        read_response = self.recorder.read(limit=0)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(None, read_response.head)

        # Read events with type1, expect 1 event.
        query_type1 = DcbQuery(items=[DcbQueryItem(types=["type1"])])
        read_response = self.recorder.read(query_type1, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(event1.data, result[0].event.data)
        self.assertEqual(event1.metadata, result[0].event.metadata)
        self.assertEqual(1 + initial_position, read_response.head)

        # Read events with type2, expect no events.
        query_type2 = DcbQuery(items=[DcbQueryItem(types=["type2"])])
        read_response = self.recorder.read(query_type2, after=initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(1 + initial_position, read_response.head)

        # Read events with tagX, expect one event.
        query_tag_x = DcbQuery(items=[DcbQueryItem(tags=["tagX"])])
        read_response = self.recorder.read(query_tag_x, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(event1.data, result[0].event.data)
        self.assertEqual(event1.metadata, result[0].event.metadata)
        self.assertEqual(1 + initial_position, read_response.head)

        # Read events with tagY, expect no events.
        query_tag_y = DcbQuery(items=[DcbQueryItem(tags=["tagY"])])
        read_response = self.recorder.read(query=query_tag_y, after=initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result), result)
        self.assertEqual(1 + initial_position, read_response.head)

        # Read events with type1 and tagX, expect one event.
        query_type1_tag_x = DcbQuery(
            items=[DcbQueryItem(types=["type1"], tags=["tagX"])]
        )
        read_response = self.recorder.read(query_type1_tag_x, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(1 + initial_position, read_response.head)

        # Read events with type1 and tagY, expect no events.
        query_type1_tag_y = DcbQuery(
            items=[DcbQueryItem(types=["type1"], tags=["tagY"])]
        )
        read_response = self.recorder.read(query_type1_tag_y, after=initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(1 + initial_position, read_response.head)

        # Read events with type2 and tagX, expect no events.
        query_type2_tag_x = DcbQuery(
            items=[DcbQueryItem(types=["type2"], tags=["tagX"])]
        )
        read_response = self.recorder.read(query_type2_tag_x, after=initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(1 + initial_position, read_response.head)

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

        # Check the returned position is 3
        self.assertEqual(3 + initial_position, position)

        # Read all, expect 3 events (in ascending order).
        read_response = self.recorder.read(after=initial_position)
        result = list(read_response)
        self.assertEqual(3, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(event1.data, result[0].event.data)
        self.assertEqual(event1.metadata, result[0].event.metadata)
        self.assertEqual(event2.event_id, result[1].event.event_id)
        self.assertEqual(event2.data, result[1].event.data)
        self.assertEqual(event2.metadata, result[1].event.metadata)
        self.assertEqual(event3.event_id, result[2].event.event_id)
        self.assertEqual(event3.data, result[2].event.data)
        self.assertEqual(event3.metadata, result[2].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)


        # Read all after 1, expect two events.
        read_response = self.recorder.read(after=1 + initial_position)
        result = list(read_response)
        self.assertEqual(2, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(event3.event_id, result[1].event.event_id)
        self.assertEqual(event3.data, result[1].event.data)
        self.assertEqual(event3.metadata, result[1].event.metadata)
        self.assertEqual(None, read_response.head)

        # Read all after 2, expect one event.
        read_response = self.recorder.read(after=2 + initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event3.event_id, result[0].event.event_id)
        self.assertEqual(event3.data, result[0].event.data)
        self.assertEqual(event3.metadata, result[0].event.metadata)
        self.assertEqual(None, read_response.head)

        # Read all after 1, limit 1, expect one event.
        read_response = self.recorder.read(after=1 + initial_position, limit=1)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(None, read_response.head)

        # Read type1 after 1, expect no events.
        read_response = self.recorder.read(query_type1, after=1 + initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(None, read_response.head)

        # Read tagX after 1, expect no events.
        read_response = self.recorder.read(query_tag_x, after=1 + initial_position)
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(None, read_response.head)

        # Read type1 and tagX after 1, expect no events.
        read_response = self.recorder.read(
            query_type1_tag_x, after=1 + initial_position
        )
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(None, read_response.head)

        # Read events with tagA, expect two events.
        query_tag_a = DcbQuery(items=[DcbQueryItem(tags=["tagA"])])
        read_response = self.recorder.read(query_tag_a, after=initial_position)
        result = list(read_response)
        self.assertEqual(2, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(event3.event_id, result[1].event.event_id)
        self.assertEqual(event3.data, result[1].event.data)
        self.assertEqual(event3.metadata, result[1].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)

        # Read events with tagA and tagB, expect one event.
        query_tag_a_and_b = DcbQuery(items=[DcbQueryItem(tags=["tagA", "tagB"])])
        read_response = self.recorder.read(query_tag_a_and_b, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)

        # Read events with tagB or tagC, expect two events.
        query_tag_b_or_c = DcbQuery(
            items=[
                DcbQueryItem(tags=["tagB"]),
                DcbQueryItem(tags=["tagC"]),
            ]
        )
        read_response = self.recorder.read(query_tag_b_or_c, after=initial_position)
        result = list(read_response)
        self.assertEqual(2, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(event3.event_id, result[1].event.event_id)
        self.assertEqual(event3.data, result[1].event.data)
        self.assertEqual(event3.metadata, result[1].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)

        # Read events with tagX or tagY, expect one event.
        query_tag_x_or_y = DcbQuery(
            items=[
                DcbQueryItem(tags=["tagX"]),
                DcbQueryItem(tags=["tagY"]),
            ]
        )
        read_response = self.recorder.read(query_tag_x_or_y, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(event1.data, result[0].event.data)
        self.assertEqual(event1.metadata, result[0].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)

        # Read events with type2 and tagA, expect one event.
        query_type2_tag_a = DcbQuery(
            items=[DcbQueryItem(types=["type2"], tags=["tagA"])]
        )
        read_response = self.recorder.read(query_type2_tag_a, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)

        # Read events with type2 and tagA after 2, expect no events.
        query_type2_tag_a = DcbQuery(
            items=[DcbQueryItem(types=["type2"], tags=["tagA"])]
        )
        read_response = self.recorder.read(
            query_type2_tag_a, after=2 + initial_position
        )
        result = list(read_response)
        self.assertEqual(0, len(result))
        self.assertEqual(None, read_response.head)

        # Read events with type2 and tagA, expect one event.
        query_type2_tag_a = DcbQuery(
            items=[DcbQueryItem(types=["type2"], tags=["tagA"])]
        )
        read_response = self.recorder.read(query_type2_tag_a, after=initial_position)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)

        # Read events with type2 and tagB, or with type3 and tagC, expect two events.
        query_type2_tag_b_or_type3_tagc = DcbQuery(
            items=[
                DcbQueryItem(types=["type2"], tags=["tagB"]),
                DcbQueryItem(types=["type3"], tags=["tagC"]),
            ]
        )
        read_response = self.recorder.read(
            query_type2_tag_b_or_type3_tagc, after=initial_position
        )
        result = list(read_response)
        self.assertEqual(2, len(result), result)
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(event3.event_id, result[1].event.event_id)
        self.assertEqual(event3.data, result[1].event.data)
        self.assertEqual(event3.metadata, result[1].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)

        # Repeat with query items in different order, expect events in ascending order.
        query_type3_tag_c_or_type2_tag_b = DcbQuery(
            items=[
                DcbQueryItem(types=["type3"], tags=["tagC"]),
                DcbQueryItem(types=["type2"], tags=["tagB"]),
            ]
        )
        read_response = self.recorder.read(
            query_type3_tag_c_or_type2_tag_b, after=initial_position
        )
        result = list(read_response)
        self.assertEqual(2, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(event3.event_id, result[1].event.event_id)
        self.assertEqual(event3.data, result[1].event.data)
        self.assertEqual(event3.metadata, result[1].event.metadata)
        self.assertEqual(3 + initial_position, read_response.head)

        # Read backwards from end, expect 3 events.
        read_response = self.recorder.read(backwards=True)
        result = list(read_response)
        self.assertEqual(3, len(result))
        self.assertEqual(event3.event_id, result[0].event.event_id)
        self.assertEqual(event3.data, result[0].event.data)
        self.assertEqual(event3.metadata, result[0].event.metadata)
        self.assertEqual(event2.event_id, result[1].event.event_id)
        self.assertEqual(event2.data, result[1].event.data)
        self.assertEqual(event2.metadata, result[1].event.metadata)
        self.assertEqual(event1.event_id, result[2].event.event_id)
        self.assertEqual(event1.data, result[2].event.data)
        self.assertEqual(event1.metadata, result[2].event.metadata)
        self.assertEqual(3, read_response.head)

        # Read backwards from end, limit 1, expect 3 events.
        read_response = self.recorder.read(backwards=True, limit=1)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event3.event_id, result[0].event.event_id)
        self.assertEqual(event3.data, result[0].event.data)
        self.assertEqual(event3.metadata, result[0].event.metadata)
        self.assertEqual(None, read_response.head)

        # Read backwards from one before end, expect 2 events.
        read_response = self.recorder.read(backwards=True, after=position)
        result = list(read_response)
        self.assertEqual(2, len(result))
        self.assertEqual(event2.event_id, result[0].event.event_id)
        self.assertEqual(event2.data, result[0].event.data)
        self.assertEqual(event2.metadata, result[0].event.metadata)
        self.assertEqual(event1.event_id, result[1].event.event_id)
        self.assertEqual(event1.data, result[1].event.data)
        self.assertEqual(event1.metadata, result[1].event.metadata)
        self.assertEqual(position - 1, read_response.head)

        # Read backwards from two before end, expect 1 events.
        read_response = self.recorder.read(backwards=True, after=position - 1)
        result = list(read_response)
        self.assertEqual(1, len(result))
        self.assertEqual(event1.event_id, result[0].event.event_id)
        self.assertEqual(event1.data, result[0].event.data)
        self.assertEqual(event1.metadata, result[0].event.metadata)
        self.assertEqual(position - 2, read_response.head)

        # Append must fail if recorded events match condition.
        event4 = DcbEvent(type="type4", data=b"data4", event_id=uuid4(), metadata={})

        # Fail because condition matches all.
        new = [event4]
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition())

        # Fail because condition matches all after 1.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(after=1))

        # Fail because condition matches type1.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_type1))

        # Fail because condition matches type2 after 1.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_type2, after=1))

        # Fail because condition matches tagX.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_tag_x))

        # Fail because condition matches tagA after 1.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_tag_a, after=1))

        # Fail because condition matches type1 and tagX.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_type1_tag_x))

        # Fail because condition matches type2 and tagA after 1.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_type2_tag_a, after=1))

        # Fail because condition matches tagA and tagB.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_tag_a_and_b))

        # Fail because condition matches tagB or tagC.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_tag_b_or_c))

        # Fail because condition matches tagX or tagY.
        with self.assertRaises(IntegrityError):
            self.recorder.append(new, DcbAppendCondition(query_tag_x_or_y))

        # Fail because condition matches with type2 and tagB, or with type3 and tagC.
        with self.assertRaises(IntegrityError):
            self.recorder.append(
                new, DcbAppendCondition(query_type2_tag_b_or_type3_tagc)
            )

        # Can append after 3.
        self.recorder.append(new)

        # Can append match type_n.
        query_type_n = DcbQuery(items=[DcbQueryItem(types=["typeN"])])
        self.recorder.append(new, DcbAppendCondition(query_type_n))

        # Can append match tagY.
        self.recorder.append(new, DcbAppendCondition(query_tag_y))

        # Can append match type1 after 1.
        self.recorder.append(
            new, DcbAppendCondition(query_type1, after=1 + initial_position)
        )

        # Can append match tagX after 1.
        self.recorder.append(
            new, DcbAppendCondition(query_tag_x, after=1 + initial_position)
        )

        # Can append match type1 and tagX after 1.
        self.recorder.append(
            new, DcbAppendCondition(query_type1_tag_x, after=1 + initial_position)
        )

        # Can append match tagX, after 1.
        self.recorder.append(
            new, DcbAppendCondition(query_tag_x, after=1 + initial_position)
        )

        # Check it works with course subscription consistency boundaries and events.
        student_id = f"student1-{uuid4()}"
        student_registered = DcbEvent(
            type="StudentRegistered",
            data=json.dumps({"name": "Student1", "max_courses": 10}).encode(),
            tags=[student_id],
            event_id=uuid4(),
            metadata={},
        )
        course_id = f"course1-{uuid4()}"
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
                    ],
                ),
                after=3,
            ),
        )
        self.recorder.append(
            events=[course_registered],
            condition=DcbAppendCondition(
                fail_if_events_match=DcbQuery(
                    items=[DcbQueryItem(tags=course_registered.tags)],
                ),
                after=3,
            ),
        )
        self.recorder.append(
            events=[student_joined_course],
            condition=DcbAppendCondition(
                fail_if_events_match=DcbQuery(
                    items=[DcbQueryItem(tags=student_joined_course.tags)],
                ),
                after=3,
            ),
        )

        read_response = self.recorder.read(after=initial_position)
        result = list(read_response)
        self.assertEqual(13, len(result))
        self.assertEqual(result[-3].event.type, student_registered.type)
        self.assertEqual(result[-2].event.type, course_registered.type)
        self.assertEqual(result[-1].event.type, student_joined_course.type)
        self.assertEqual(result[-3].event.data, student_registered.data)
        self.assertEqual(result[-2].event.data, course_registered.data)
        self.assertEqual(result[-1].event.data, student_joined_course.data)
        self.assertEqual(result[-3].event.tags, student_registered.tags)
        self.assertEqual(result[-2].event.tags, course_registered.tags)
        self.assertEqual(result[-1].event.tags, student_joined_course.tags)
        self.assertEqual(13 + initial_position, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=student_registered.tags)],
            ),
            after=initial_position,
        )
        self.assertEqual(2, len(list(read_response)))
        self.assertEqual(13 + initial_position, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=course_registered.tags)],
            ),
            after=initial_position,
        )
        self.assertEqual(2, len(list(read_response)))
        self.assertEqual(13 + initial_position, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=student_joined_course.tags)],
            ),
            after=initial_position,
        )
        self.assertEqual(1, len(list(read_response)))
        self.assertEqual(13 + initial_position, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=student_registered.tags)],
            ),
            after=2 + initial_position,
        )
        self.assertEqual(2, len(list(read_response)))
        self.assertEqual(None, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=course_registered.tags)],
            ),
            after=2 + initial_position,
        )
        self.assertEqual(2, len(list(read_response)))
        self.assertEqual(None, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=student_joined_course.tags)],
            ),
            after=2 + initial_position,
        )
        self.assertEqual(1, len(list(read_response)))
        self.assertEqual(None, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=student_registered.tags)],
            ),
            after=2 + initial_position,
            limit=1,
        )
        self.assertEqual(1, len(list(read_response)))
        self.assertEqual(None, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=course_registered.tags)],
            ),
            after=2 + initial_position,
            limit=1,
        )
        self.assertEqual(1, len(list(read_response)))
        self.assertEqual(None, read_response.head)

        read_response = self.recorder.read(
            query=DcbQuery(
                items=[DcbQueryItem(tags=student_joined_course.tags)],
            ),
            after=2 + initial_position,
            limit=1,
        )
        self.assertEqual(1, len(list(read_response)))
        self.assertEqual(None, read_response.head)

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
        read_response = self.recorder.read(
            query=consistency_boundary,
            after=initial_position,
        )
        self.assertEqual(3, len(list(read_response)))
        self.assertEqual(13 + initial_position, read_response.head)

        # # Check it works with appointment booking.
        # appointment_id = f"appointment-{uuid4()}"
        # tags = [
        #     f"slot:2025-07-10-{hour:02}-{minute:02}"
        #     for hour in range(13, 18)
        #     for minute in range(0, 60)
        # ]
        # appointment_scheduled = DcbEvent(
        #     type="AppointmentSchedules",
        #     data=json.dumps({"name": "ABC"}).encode(),
        #     tags=tags,
        # )
        # started = datetime.datetime.now()
        # eventstore.append(
        #     events=[appointment_scheduled],
        #     condition=DcbAppendCondition(
        #         fail_if_events_match=DcbQuery(
        #             items=[DcbQueryItem(tags=tags)],
        #         ),
        #     ),
        # )
        # print("Event appended:", datetime.datetime.now() - started)
        # started = datetime.datetime.now()
        # with self.assertRaises(IntegrityError):
        #     eventstore.append(
        #         events=[appointment_scheduled],
        #         condition=DcbAppendCondition(
        #             fail_if_events_match=DcbQuery(
        #                 items=[DcbQueryItem(tags=tags)],
        #             ),
        #         ),
        #     )
        # print("Conflict detected:", datetime.datetime.now() - started)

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

    def test_insert_tracking(self) -> None:
        max_tracking_id = self.recorder.max_tracking_id("some-context")
        self.assertIsNone(max_tracking_id)
        self.recorder.insert_tracking(
            Tracking(context_name="some-context", notification_id=2)
        )
        max_tracking_id = self.recorder.max_tracking_id("some-context")
        self.assertEqual(2, max_tracking_id)
        self.recorder.append(
            events=[],
            tracking=Tracking(
                context_name="some-context",
                notification_id=4,
            ),
        )
        max_tracking_id = self.recorder.max_tracking_id("some-context")
        self.assertEqual(4, max_tracking_id)


class EnsureSubscriptionBlockAndReceive(threading.Thread):
    def __init__(self, subscription: DcbSubscription[Any]):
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
