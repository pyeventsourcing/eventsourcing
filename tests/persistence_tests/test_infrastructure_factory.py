from typing import TYPE_CHECKING, Any
from unittest.case import TestCase

import eventsourcing.popo
from eventsourcing.common import Environment
from eventsourcing.dataclasses.legacy import LegacyJSONTranscoder
from eventsourcing.errors import InfrastructureFactoryError, ProgrammingError
from eventsourcing.persistence.streams import (
    AbstractApplicationRecorder,
    StreamedDecisionMapper,
    StreamsEventStore,
    StreamsInfrastructureFactory,
)
from eventsourcing.utils import get_topic

if TYPE_CHECKING:
    from eventsourcing.dataclasses import Decision
    from eventsourcing.persistence.common import AbstractTrackingRecorder


class TestInfrastructureFactory(TestCase):
    def test_constructs_popo_factory_by_default(self) -> None:
        factory: StreamsInfrastructureFactory[AbstractTrackingRecorder] = (
            StreamsInfrastructureFactory.construct(Environment())
        )
        self.assertIsInstance(factory, StreamsInfrastructureFactory)
        self.assertIsInstance(factory, eventsourcing.popo.POPOFactoryStreams)

    def test_construct_raises_exception_when_persistence_module_is_invalid(
        self,
    ) -> None:
        with self.assertRaises(InfrastructureFactoryError):
            StreamsInfrastructureFactory.construct(
                Environment(
                    env={
                        StreamsInfrastructureFactory.PERSISTENCE_MODULE: "invalid topic"
                    }
                )
            )

        with self.assertRaises(InfrastructureFactoryError):
            StreamsInfrastructureFactory.construct(
                Environment(
                    env={
                        StreamsInfrastructureFactory.PERSISTENCE_MODULE: get_topic(
                            object
                        )
                    }
                )
            )

    def test_construct_mapper(self) -> None:
        # No environment variables.
        factory: StreamsInfrastructureFactory[AbstractTrackingRecorder] = (
            StreamsInfrastructureFactory.construct(Environment())
        )
        with self.assertRaises(ProgrammingError) as cm:
            factory.mapper()
        self.assertIn("Please set TRANSCODER_TOPIC", str(cm.exception))

        env = Environment(
            env={
                StreamsInfrastructureFactory.TRANSCODER_TOPIC: get_topic(
                    LegacyJSONTranscoder
                ),
            }
        )

        factory = StreamsInfrastructureFactory.construct(env)
        mapper: StreamedDecisionMapper[Any] = factory.mapper()

        self.assertIsInstance(mapper, StreamedDecisionMapper)
        self.assertIsInstance(mapper.transcoder, LegacyJSONTranscoder)

        # MYAPP_MAPPER_TOPIC set to MyMapper.
        env = Environment(
            env={
                "MYAPP_" + StreamsInfrastructureFactory.MAPPER_TOPIC: get_topic(
                    StreamedDecisionMapper
                ),
                "MYAPP_" + StreamsInfrastructureFactory.TRANSCODER_TOPIC: get_topic(
                    LegacyJSONTranscoder
                ),
            }
        )
        factory = StreamsInfrastructureFactory.construct(
            environment=Environment("MyApp", env)
        )
        mapper = factory.mapper()
        self.assertIsInstance(mapper, StreamedDecisionMapper)
        self.assertIsInstance(mapper.transcoder, LegacyJSONTranscoder)

    def test_construct_event_store(self) -> None:
        factory: StreamsInfrastructureFactory[AbstractTrackingRecorder] = (
            StreamsInfrastructureFactory.construct(
                Environment(
                    env={
                        "MAPPER_TOPIC": get_topic(StreamedDecisionMapper),
                        "TRANSCODER_TOPIC": get_topic(LegacyJSONTranscoder),
                    }
                )
            )
        )
        event_store: StreamsEventStore[Decision] = factory.event_store()
        self.assertIsInstance(event_store, StreamsEventStore)
        self.assertIsInstance(event_store.mapper, StreamedDecisionMapper)
        self.assertIsInstance(event_store.recorder, AbstractApplicationRecorder)

        my_mapper: StreamedDecisionMapper[Decision] = factory.mapper()
        event_store = factory.event_store(mapper=my_mapper)
        self.assertEqual(id(event_store.mapper), id(my_mapper))

        my_recorder = factory.aggregate_recorder()
        event_store = factory.event_store(recorder=my_recorder)
        self.assertEqual(id(event_store.recorder), id(my_recorder))
