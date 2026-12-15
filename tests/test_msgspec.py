from copy import deepcopy
from threading import Thread
from typing import override
from unittest import TestCase
from uuid import UUID, uuid4

from eventsourcing.msgspec import Immutable
from eventsourcing.msgspec.immutable import Decision
from eventsourcing.msgspec.transcoder import Transcoder
from eventsourcing.tests.persistence import (
    StreamEventMapperTestCase,
    TaggedDecisionMapperTestCase,
    TranscoderTestCase,
)


class MyMsgspecDecision(Decision):
    a: str


class TestDecision(TestCase):
    def test_my_decision(self) -> None:
        # Trying to isolate segmentation violation in Python3.13 with
        # projection using DCB application with ImMemoryDcbRecorder and
        # eventsourcing.dcb.msgspec.Decision. One suspect is deepcopy of
        # msgspec.Struct subclasses, perhaps when crossing threads. This
        # test tries to replicate what InMemoryDcbRecorder does with a
        # subscription (deepcopy on a different thread). However, no segv.
        m = MyMsgspecDecision(a="a")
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


class TestMsgspecTranscoder(TranscoderTestCase[TranscoderTestCaseDecisionFixture]):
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


class TestMsgspecTaggedDecisionMapper(TaggedDecisionMapperTestCase[Decision]):
    transcoder_class = Transcoder

    def test_tagged_event_mapper(self) -> None:
        super()._test_tagged_event_mapper()

    @override
    def construct_decision(self) -> Decision:
        return MyMsgspecDecision(a="1")


class TestMsgspecTranscoderWithStreamEventMapper(StreamEventMapperTestCase[Decision]):
    transcoder_class = Transcoder

    def test_aggregate_event_mapper(self) -> None:
        super()._test_aggregate_event_mapper()

    @override
    def construct_decision(self) -> Decision:
        return MyMsgspecDecision(a="1")


del TranscoderTestCase
