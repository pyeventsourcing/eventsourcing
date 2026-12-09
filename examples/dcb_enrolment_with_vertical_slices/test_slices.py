from __future__ import annotations

from unittest import TestCase

from eventsourcing.domain import Tagged
from eventsourcing.testing.slices import given, when
from examples.dcb_enrolment.interface import (
    AlreadyJoinedError,
    CourseNotFoundError,
    FullyBookedError,
    NotAlreadyJoinedError,
    StudentNotFoundError,
    TooManyCoursesError,
)
from examples.dcb_enrolment_with_vertical_slices.application import (
    Course,
    CourseIDs,
    CourseNames,
    CourseNameUpdated,
    CoursePlacesUpdated,
    CourseRegistered,
    RegisterCourse,
    RegisterStudent,
    Student,
    StudentJoinedCourse,
    StudentJoinsCourse,
    StudentLeavesCourse,
    StudentLeftCourse,
    StudentMaxCoursesUpdated,
    StudentNames,
    StudentNameUpdated,
    StudentRegistered,
    StudentsIDs,
    UpdateCourseName,
    UpdateMaxCourses,
    UpdatePlaces,
    UpdateStudentName,
)


class TestEnrolmentSlices(TestCase):
    # --- RegisterStudent ---

    def test_register_student(self) -> None:
        given().when(s := RegisterStudent(name="Alice", max_courses=3)).then(
            Tagged(
                decision=StudentRegistered(
                    student_id=s.student_id, name="Alice", max_courses=3
                ),
                tags=[s.student_id],
            )
        )

    # --- UpdateStudentName ---

    def test_update_student_name(self) -> None:
        student_id = "student-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
        ).when(
            UpdateStudentName(student_id, "Bob"),
        ).then(
            Tagged(
                decision=StudentNameUpdated(student_id=student_id, name="Bob"),
                tags=[student_id],
            )
        )

    def test_update_student_name_after_previous_rename(self) -> None:
        student_id = "student-1"

        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=StudentNameUpdated(student_id=student_id, name="Bob"),
                tags=[student_id],
            ),
        ).when(
            UpdateStudentName(student_id, "Charlie"),
        ).then(
            Tagged(
                decision=StudentNameUpdated(student_id=student_id, name="Charlie"),
                tags=[student_id],
            )
        )

    # --- UpdateMaxCourses ---

    def test_update_max_courses(self) -> None:
        student_id = "student-1"

        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
        ).when(
            UpdateMaxCourses(student_id, 5),
        ).then(
            Tagged(
                decision=StudentMaxCoursesUpdated(student_id=student_id, max_courses=5),
                tags=[student_id],
            )
        )

    # --- RegisterCourse ---

    def test_register_course(self) -> None:
        given().when(s := RegisterCourse(name="Maths", places=10)).then(
            Tagged(
                decision=CourseRegistered(
                    course_id=s.course_id, name="Maths", places=10
                ),
                tags=[s.course_id],
            )
        )

    # --- UpdateCourseName ---

    def test_update_course_name(self) -> None:
        course_id = "course-1"
        given(
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
        ).when(
            UpdateCourseName(course_id, "Mathematics"),
        ).then(
            Tagged(
                decision=CourseNameUpdated(course_id=course_id, name="Mathematics"),
                tags=[course_id],
            )
        )

    # --- UpdatePlaces ---

    def test_update_places(self) -> None:
        course_id = "course-1"
        given(
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
        ).when(
            UpdatePlaces(course_id, 20),
        ).then(
            Tagged(
                decision=CoursePlacesUpdated(course_id=course_id, places=20),
                tags=[course_id],
            )
        )

    # --- StudentJoinsCourse ---

    def test_student_joins_course(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then(
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=course_id
                ),
                tags=[student_id, course_id],
            )
        )

    def test_student_joins_course_fully_booked(self) -> None:
        student_id = "student-1"
        other_student_id = "student-2"
        course_id = "course-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=1),
                tags=[course_id],
            ),
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=other_student_id, course_id=course_id
                ),
                tags=[other_student_id, course_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then_raises(
            FullyBookedError
        )

    def test_student_joins_course_too_many_courses(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        other_course_id = "course-2"

        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=1
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=other_course_id
                ),
                tags=[student_id, other_course_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then_raises(
            TooManyCoursesError
        )

    def test_student_joins_course_already_joined(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=course_id
                ),
                tags=[student_id, course_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then_raises(
            AlreadyJoinedError
        )

    def test_student_joins_course_student_not_found(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        given(
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then_raises(
            StudentNotFoundError
        )

    def test_student_joins_course_course_not_found(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then_raises(
            CourseNotFoundError
        )

    # --- StudentLeavesCourse ---

    def test_student_leaves_course(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=course_id
                ),
                tags=[student_id, course_id],
            ),
        ).when(
            StudentLeavesCourse(student_id, course_id),
        ).then(
            Tagged(
                decision=StudentLeftCourse(student_id=student_id, course_id=course_id),
                tags=[student_id, course_id],
            )
        )

    def test_student_leaves_course_not_already_joined(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
        ).when(
            StudentLeavesCourse(student_id, course_id),
        ).then_raises(
            NotAlreadyJoinedError
        )

    # --- StudentJoinsCourse with updated max_courses and places ---

    def test_student_joins_after_max_courses_updated(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        other_course_id = "course-2"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=1
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=StudentMaxCoursesUpdated(student_id=student_id, max_courses=2),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=other_course_id
                ),
                tags=[student_id, other_course_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then(
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=course_id
                ),
                tags=[student_id, course_id],
            )
        )

    def test_student_joins_after_places_updated(self) -> None:
        student_id = "student-1"
        other_student_id = "student-2"
        course_id = "course-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=1),
                tags=[course_id],
            ),
            Tagged(
                decision=CoursePlacesUpdated(course_id=course_id, places=2),
                tags=[course_id],
            ),
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=other_student_id, course_id=course_id
                ),
                tags=[other_student_id, course_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then(
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=course_id
                ),
                tags=[student_id, course_id],
            )
        )

    # --- StudentJoinsCourse after leaving ---

    def test_student_rejoins_after_leaving(self) -> None:
        student_id = "student-1"
        course_id = "course-1"
        given(
            Tagged(
                decision=StudentRegistered(
                    student_id=student_id, name="Alice", max_courses=3
                ),
                tags=[student_id],
            ),
            Tagged(
                decision=CourseRegistered(course_id=course_id, name="Maths", places=10),
                tags=[course_id],
            ),
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=course_id
                ),
                tags=[student_id, course_id],
            ),
            Tagged(
                decision=StudentLeftCourse(student_id=student_id, course_id=course_id),
                tags=[student_id, course_id],
            ),
        ).when(
            StudentJoinsCourse(student_id, course_id),
        ).then(
            Tagged(
                decision=StudentJoinedCourse(
                    student_id=student_id, course_id=course_id
                ),
                tags=[student_id, course_id],
            )
        )

    # --- StudentsIDs (read-only projection) ---

    def test_students_ids_empty(self) -> None:
        self.assertEqual(given().when(StudentsIDs("course-1")).then().student_ids, [])

    def test_students_ids_with_joins(self) -> None:
        course_id = "course-1"
        self.assertEqual(
            given(
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id="student-1", course_id=course_id
                    ),
                    tags=["student-1", course_id],
                ),
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id="student-2", course_id=course_id
                    ),
                    tags=["student-2", course_id],
                ),
            )
            .when(StudentsIDs(course_id))
            .then()
            .student_ids,
            ["student-1", "student-2"],
        )

    def test_students_ids_after_leave(self) -> None:
        course_id = "course-1"
        self.assertEqual(
            given(
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id="student-1", course_id=course_id
                    ),
                    tags=["student-1", course_id],
                ),
                Tagged(
                    decision=StudentLeftCourse(
                        student_id="student-1", course_id=course_id
                    ),
                    tags=["student-1", course_id],
                ),
            )
            .when(StudentsIDs(course_id))
            .then()
            .student_ids,
            [],
        )

    # --- StudentNames (read-only projection) ---

    def test_student_names_empty(self) -> None:
        self.assertEqual(given().when(StudentNames([])).then().names, [])

    def test_student_names(self) -> None:
        self.assertEqual(
            given(
                Tagged(
                    decision=StudentRegistered(
                        student_id="student-1", name="Alice", max_courses=3
                    ),
                    tags=["student-1"],
                ),
                Tagged(
                    decision=StudentRegistered(
                        student_id="student-2", name="Bob", max_courses=3
                    ),
                    tags=["student-2"],
                ),
            )
            .when(StudentNames(["student-1", "student-2"]))
            .then()
            .names,
            ["Alice", "Bob"],
        )

    def test_student_names_after_update(self) -> None:
        self.assertEqual(
            given(
                Tagged(
                    decision=StudentRegistered(
                        student_id="student-1", name="Alice", max_courses=3
                    ),
                    tags=["student-1"],
                ),
                Tagged(
                    decision=StudentNameUpdated(student_id="student-1", name="Alicia"),
                    tags=["student-1"],
                ),
            )
            .when(StudentNames(["student-1"]))
            .then()
            .names,
            ["Alicia"],
        )

    # --- CourseIDs (read-only projection) ---

    def test_course_ids_empty(self) -> None:
        self.assertEqual(given().when(CourseIDs("student-1")).then().course_ids, [])

    def test_course_ids_with_joins(self) -> None:
        student_id = "student-1"
        self.assertEqual(
            given(
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id=student_id, course_id="course-1"
                    ),
                    tags=[student_id, "course-1"],
                ),
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id=student_id, course_id="course-2"
                    ),
                    tags=[student_id, "course-2"],
                ),
            )
            .when(CourseIDs(student_id))
            .then()
            .course_ids,
            ["course-1", "course-2"],
        )

    def test_course_ids_after_leave(self) -> None:
        student_id = "student-1"
        self.assertEqual(
            given(
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id=student_id, course_id="course-1"
                    ),
                    tags=[student_id, "course-1"],
                ),
                Tagged(
                    decision=StudentLeftCourse(
                        student_id=student_id, course_id="course-1"
                    ),
                    tags=[student_id, "course-1"],
                ),
            )
            .when(CourseIDs(student_id))
            .then()
            .course_ids,
            [],
        )

    # --- CourseNames (read-only projection) ---

    def test_course_names_empty(self) -> None:
        self.assertEqual(given().when(CourseNames([])).then().names, [])

    def test_course_names(self) -> None:
        self.assertEqual(
            ["Maths", "Physics"],
            when(CourseNames(["course-1", "course-2"]))
            .given(
                Tagged(
                    decision=CourseRegistered(
                        course_id="course-1", name="Maths", places=10
                    ),
                    tags=["course-1"],
                ),
                Tagged(
                    decision=CourseRegistered(
                        course_id="course-2", name="Physics", places=20
                    ),
                    tags=["course-2"],
                ),
            )
            .then()
            .names,
        )

    def test_course_names_after_update(self) -> None:
        self.assertEqual(
            when(CourseNames(["course-1"]))
            .given(
                Tagged(
                    decision=CourseRegistered(
                        course_id="course-1", name="Maths", places=10
                    ),
                    tags=["course-1"],
                ),
                Tagged(
                    decision=CourseNameUpdated(
                        course_id="course-1", name="Mathematics"
                    ),
                    tags=["course-1"],
                ),
            )
            .then()
            .names,
            ["Mathematics"],
        )

    # --- Student (read-only projection) ---

    def test_student_projection(self) -> None:
        student_id = "student-1"
        student = (
            given(
                Tagged(
                    decision=StudentRegistered(
                        student_id=student_id, name="Alice", max_courses=3
                    ),
                    tags=[student_id],
                ),
            )
            .when(Student(student_id))
            .then()
        )
        self.assertTrue(student.student_was_registered)
        self.assertEqual(student.name, "Alice")
        self.assertEqual(student.max_courses, 3)
        self.assertEqual(student.course_ids, [])

    def test_student_projection_with_updates_and_courses(self) -> None:
        student_id = "student-1"
        student = (
            given(
                Tagged(
                    decision=StudentRegistered(
                        student_id=student_id, name="Alice", max_courses=3
                    ),
                    tags=[student_id],
                ),
                Tagged(
                    decision=StudentNameUpdated(student_id=student_id, name="Alicia"),
                    tags=[student_id],
                ),
                Tagged(
                    decision=StudentMaxCoursesUpdated(
                        student_id=student_id, max_courses=5
                    ),
                    tags=[student_id],
                ),
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id=student_id, course_id="course-1"
                    ),
                    tags=[student_id, "course-1"],
                ),
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id=student_id, course_id="course-2"
                    ),
                    tags=[student_id, "course-2"],
                ),
                Tagged(
                    decision=StudentLeftCourse(
                        student_id=student_id, course_id="course-1"
                    ),
                    tags=[student_id, "course-1"],
                ),
            )
            .when(Student(student_id))
            .then()
        )
        self.assertEqual(student.name, "Alicia")
        self.assertEqual(student.max_courses, 5)
        self.assertEqual(student.course_ids, ["course-2"])

    # --- Course (read-only projection) ---

    def test_course_projection(self) -> None:
        course_id = "course-1"
        course = (
            given(
                Tagged(
                    decision=CourseRegistered(
                        course_id=course_id, name="Maths", places=10
                    ),
                    tags=[course_id],
                ),
            )
            .when(Course(course_id))
            .then()
        )
        self.assertTrue(course.course_was_registered)
        self.assertEqual(course.name, "Maths")
        self.assertEqual(course.places, 10)
        self.assertEqual(course.student_ids, [])

    def test_course_projection_with_updates_and_students(self) -> None:
        course_id = "course-1"
        course = (
            given(
                Tagged(
                    decision=CourseRegistered(
                        course_id=course_id, name="Maths", places=10
                    ),
                    tags=[course_id],
                ),
                Tagged(
                    decision=CourseNameUpdated(course_id=course_id, name="Mathematics"),
                    tags=[course_id],
                ),
                Tagged(
                    decision=CoursePlacesUpdated(course_id=course_id, places=20),
                    tags=[course_id],
                ),
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id="student-1", course_id=course_id
                    ),
                    tags=["student-1", course_id],
                ),
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id="student-2", course_id=course_id
                    ),
                    tags=["student-2", course_id],
                ),
                Tagged(
                    decision=StudentLeftCourse(
                        student_id="student-1", course_id=course_id
                    ),
                    tags=["student-1", course_id],
                ),
            )
            .when(Course(course_id))
            .then()
        )
        self.assertEqual(course.name, "Mathematics")
        self.assertEqual(course.places, 20)
        self.assertEqual(course.student_ids, ["student-2"])

    def test_when_given_then_course_projection_with_updates_and_students(self) -> None:
        course_id = "course-1"
        mathematics = "Mathematics"
        places = 20
        student2 = "student-2"

        course = (
            given(
                Tagged(
                    decision=CourseRegistered(
                        course_id=course_id, name="Maths", places=10
                    ),
                    tags=[course_id],
                ),
                Tagged(
                    decision=CourseNameUpdated(course_id=course_id, name=mathematics),
                    tags=[course_id],
                ),
                Tagged(
                    decision=CoursePlacesUpdated(course_id=course_id, places=places),
                    tags=[course_id],
                ),
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id="student-1", course_id=course_id
                    ),
                    tags=["student-1", course_id],
                ),
                Tagged(
                    decision=StudentJoinedCourse(
                        student_id=student2, course_id=course_id
                    ),
                    tags=[student2, course_id],
                ),
                Tagged(
                    decision=StudentLeftCourse(
                        student_id="student-1", course_id=course_id
                    ),
                    tags=["student-1", course_id],
                ),
            )
            .when(Course(course_id))
            .then()
        )

        self.assertEqual(course.name, mathematics)
        self.assertEqual(course.places, places)
        self.assertEqual(course.student_ids, [student2])
