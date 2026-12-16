import os
from typing import override
from unittest import TestCase

from eventsourcing.tests.aggregates_application import (
    TestAggregatesApplication,
    TestBankAccountAggregatesApplications,
)
from eventsourcing.tests.postgres_utils import drop_tables


class WithPostgres(TestCase):
    expected_factory_topic = "eventsourcing.postgres.streams:PostgresFactoryStreams"
    postgres_dbname = "eventsourcing"
    postgres_schema = "public"
    postgres_enable_db_functions = "n"

    @override
    def setUp(self) -> None:
        super().setUp()

        os.environ["PERSISTENCE_MODULE"] = "eventsourcing.postgres"
        os.environ["CREATE_TABLE"] = "y"
        os.environ["POSTGRES_DBNAME"] = self.postgres_dbname
        os.environ["POSTGRES_HOST"] = "127.0.0.1"
        os.environ["POSTGRES_PORT"] = "5432"
        os.environ["POSTGRES_USER"] = "eventsourcing"
        os.environ["POSTGRES_PASSWORD"] = "eventsourcing"  # noqa: S105
        os.environ["POSTGRES_SCHEMA"] = self.postgres_schema
        os.environ["POSTGRES_ENABLE_DB_FUNCTIONS"] = self.postgres_enable_db_functions
        drop_tables()

    @override
    def tearDown(self) -> None:
        drop_tables()

        del os.environ["PERSISTENCE_MODULE"]
        del os.environ["CREATE_TABLE"]
        del os.environ["POSTGRES_DBNAME"]
        del os.environ["POSTGRES_HOST"]
        del os.environ["POSTGRES_PORT"]
        del os.environ["POSTGRES_USER"]
        del os.environ["POSTGRES_PASSWORD"]
        del os.environ["POSTGRES_SCHEMA"]
        del os.environ["POSTGRES_ENABLE_DB_FUNCTIONS"]

        super().tearDown()


class TestApplicationWithPostgres(WithPostgres, TestAggregatesApplication):
    pass


class TestApplicationWithPostgresEnableFunctions(
    WithPostgres, TestAggregatesApplication
):
    pass


class TestApplicationWithPostgresSchemaEnableFunctions(
    WithPostgres, TestAggregatesApplication
):
    postgres_schema = "myschema"
    postgres_enable_db_functions = "y"


class TestApplicationWithPostgresSchemaNoPublic(
    WithPostgres, TestAggregatesApplication
):
    postgres_dbname = "eventsourcing_nopublic"
    postgres_schema = "myschema"


class TestApplicationWithPostgresSchemaNoPublicEnableFunctions(
    WithPostgres, TestAggregatesApplication
):
    postgres_dbname = "eventsourcing_nopublic"
    postgres_schema = "myschema"
    postgres_enable_db_functions = "y"


class TestBankAccountAggregatesWithPostgres(
    WithPostgres, TestBankAccountAggregatesApplications
):
    pass


del TestAggregatesApplication
del TestBankAccountAggregatesApplications
del WithPostgres
