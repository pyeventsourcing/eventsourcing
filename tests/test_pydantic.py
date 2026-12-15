from copy import deepcopy
from threading import Thread
from typing import Any, Self, get_args, override
from unittest import TestCase
from uuid import UUID, uuid4

from pydantic import GetCoreSchemaHandler
from pydantic_core import core_schema

from eventsourcing.pydantic import Decision, Immutable, Transcoder
from eventsourcing.tests.persistence import (
    StreamEventMapperTestCase,
    TaggedDecisionMapperTestCase,
    TranscoderTestCase,
)


class MyPydanticDecision(Decision):
    a: str


class TestDecision(TestCase):
    def test_my_decision(self) -> None:
        m = MyPydanticDecision(a="a")

        d = m.as_dict()
        self.assertEqual(d, {"a": "a"})

        self.assertEqual(deepcopy(m), m)

        def f() -> None:
            self.assertEqual(deepcopy(m), m)

        t = Thread(target=f)
        t.start()
        t.join()


class CustomType1(Immutable):
    value: UUID


class CustomType2(Immutable):
    value: CustomType1


class MyStr(str):
    __slots__ = ()

    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        return core_schema.no_info_after_validator_function(
            cls.validate,
            handler(str),  # Validates input as a standard str first
        )

    @classmethod
    def validate(cls, value: str) -> Self:
        # Add custom validation or transformation logic here
        return cls(value)


class MyInt(int):
    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        return core_schema.no_info_after_validator_function(
            cls.validate,
            handler(int),  # Validates input as a standard int first
        )

    @classmethod
    def validate(cls, value: int) -> Self:
        # Add custom validation or transformation logic here
        return cls(value)


class MyDict[KT, VT](dict[KT, VT]):
    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        args = get_args(source_type)
        dict_schema = (
            handler(dict[args[0], args[1]])  # type: ignore[valid-type]
            if len(args) == 2
            else handler(dict)
        )
        return core_schema.no_info_after_validator_function(
            cls.validate,
            dict_schema,
        )

    @classmethod
    def validate(cls, value: dict[KT, VT]) -> Self:
        # Add custom validation or transformation logic here
        return cls(value)


class MyList[T](list[T]):
    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        args = get_args(source_type)
        list_schema = (
            handler(list[args[0]])  # type: ignore[valid-type]
            if len(args) == 1
            else handler(list)
        )
        return core_schema.no_info_after_validator_function(
            cls.validate,
            list_schema,
        )

    @classmethod
    def validate(cls, value: list[T]) -> Self:
        # Add custom validation or transformation logic here
        return cls(value)


class MyFrozenset[T](frozenset[T]):
    @classmethod
    def __get_pydantic_core_schema__(
        cls, source_type: Any, handler: GetCoreSchemaHandler
    ) -> core_schema.CoreSchema:
        args = get_args(source_type)
        list_schema = (
            handler(frozenset[args[0]])  # type: ignore[valid-type]
            if len(args) == 1
            else handler(frozenset)
        )
        return core_schema.no_info_after_validator_function(
            cls.validate,
            list_schema,
        )

    @classmethod
    def validate(cls, value: frozenset[T]) -> Self:
        # Add custom validation or transformation logic here
        return cls(value)


class TranscoderTestCaseDecisionFixture(Decision):
    cus1: CustomType1
    cus2: CustomType2
    my_str: MyStr
    my_int: MyInt
    my_dict: MyDict[MyStr, MyInt]
    my_list: MyList[MyStr]
    my_frozenset: MyFrozenset[MyInt]


class TestPydanticTranscoder(TranscoderTestCase[TranscoderTestCaseDecisionFixture]):
    @override
    def construct_transcoder(self) -> Transcoder:
        return Transcoder()

    @override
    def construct_decision(self) -> TranscoderTestCaseDecisionFixture:
        return TranscoderTestCaseDecisionFixture(
            cus1=CustomType1(value=uuid4()),
            cus2=CustomType2(value=CustomType1(value=uuid4())),
            my_str=MyStr("foo"),
            my_int=MyInt(42),
            my_dict=MyDict({MyStr("bar"): MyInt(99)}),
            my_list=MyList([MyStr("bar")]),
            my_frozenset=MyFrozenset([MyInt(1), MyInt(2)]),
        )

    def check_copy(
        self,
        original: TranscoderTestCaseDecisionFixture,
        copy: TranscoderTestCaseDecisionFixture,
    ) -> None:
        self.assertEqual(original, copy)
        self.assertIsInstance(copy.cus1, CustomType1)
        self.assertIsInstance(copy.cus2, CustomType2)
        self.assertIsInstance(copy.cus2.value, CustomType1)
        self.assertIsInstance(copy.my_str, MyStr)
        self.assertIsInstance(copy.my_int, MyInt)
        self.assertIsInstance(copy.my_dict, MyDict)
        self.assertIsInstance(copy.my_frozenset, MyFrozenset)
        self.assertIsInstance(next(iter(copy.my_dict.keys())), MyStr)
        self.assertIsInstance(next(iter(copy.my_dict.values())), MyInt)
        self.assertIsInstance(next(iter(copy.my_list)), MyStr)
        self.assertIsInstance(next(iter(copy.my_frozenset)), MyInt)


class TestPydanticTranscoderWithTaggedDecisionMapper(
    TaggedDecisionMapperTestCase[Decision]
):
    transcoder_class = Transcoder

    def test_tagged_event_mapper(self) -> None:
        super()._test_tagged_event_mapper()

    @override
    def construct_decision(self) -> Decision:
        return MyPydanticDecision(a="1")


class TestPydanticTranscoderWithStreamEventMapper(StreamEventMapperTestCase[Decision]):
    transcoder_class = Transcoder

    def test_aggregate_event_mapper(self) -> None:
        super()._test_aggregate_event_mapper()

    @override
    def construct_decision(self) -> Decision:
        return MyPydanticDecision(a="1")


del TranscoderTestCase
