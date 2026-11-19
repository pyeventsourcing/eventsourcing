from __future__ import annotations

from typing import ClassVar

from eventsourcing.tests.projection import AggregatesToAggregatesTestCase


class TestAggregatesToAggregatesWithPOPO(AggregatesToAggregatesTestCase):
    env: ClassVar[dict[str, str]] = {
        "PERSISTENCE_MODULE": "eventsourcing.popo",
    }


del AggregatesToAggregatesTestCase
