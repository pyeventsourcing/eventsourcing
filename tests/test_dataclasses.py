from dataclasses import dataclass
from datetime import date, datetime
from typing import override
from uuid import UUID, uuid4

from eventsourcing.dataclasses import Decision, Immutable, Transcoder
from eventsourcing.tests.persistence import (
    StreamEventMapperTestCase,
    TaggedDecisionMapperTestCase,
    TranscoderTestCase,
)
from eventsourcing.timestamp import datetime_now_with_tzinfo


class CustomType1(Immutable):
    value: UUID


class CustomType2(Immutable):
    value: CustomType1


class MyStr(str):
    __slots__ = ()


class MyInt(int):
    pass


class MyDict[KT, VT](dict[KT, VT]):
    pass


class MyList[T](list[T]):
    pass


class MyFrozenset[T](frozenset[T]):
    pass


class TranscoderTestCaseDecisionFixture(Decision):
    cus1: CustomType1
    cus2: CustomType2
    my_str: MyStr
    my_int: MyInt
    my_dict: MyDict[MyStr, MyInt]
    my_list: MyList[MyStr]
    my_frozenset: MyFrozenset[MyInt]


class TestDataclassTranscoder(TranscoderTestCase[TranscoderTestCaseDecisionFixture]):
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
            my_frozenset=MyFrozenset({MyInt(1), MyInt(2)}),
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


@dataclass
class CustomType:
    a: str
    b: UUID
    c: datetime
    d: date
    e: int
    f: tuple[int, ...]
    g: tuple[int] | None


class MyDataclassDecision(Decision):
    x: CustomType


class TestDataclassTranscoderWithTaggedDecisionMapper(
    TaggedDecisionMapperTestCase[Decision]
):
    transcoder_class = Transcoder

    def test_tagged_event_mapper(self) -> None:
        super()._test_tagged_event_mapper()

    @override
    def construct_decision(self) -> Decision:
        return MyDataclassDecision(
            x=CustomType(
                a="1",
                b=uuid4(),
                c=datetime_now_with_tzinfo(),
                d=date(2001, 1, 2),
                e=15,
                f=(1, 2, 3),
                g=None,
            )
        )


class TestDataclassTranscoderWithStreamEventMapper(StreamEventMapperTestCase[Decision]):
    transcoder_class = Transcoder

    def test_aggregate_event_mapper(self) -> None:
        super()._test_aggregate_event_mapper()

    @override
    def construct_decision(self) -> Decision:
        return MyDataclassDecision(
            x=CustomType(
                a="1",
                b=uuid4(),
                c=datetime_now_with_tzinfo(),
                d=date(2001, 1, 2),
                e=15,
                f=(1, 2, 3),
                g=None,
            )
        )


del TranscoderTestCase
