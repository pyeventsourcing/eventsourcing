from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, override

from eventsourcing.domain import Streamed
from eventsourcing.persistence.common import AbstractTrackingRecorder
from eventsourcing.postgres import PostgresTrackingRecorder
from eventsourcing.projection import TrackingRecorderPolicy
from eventsourcing.pydantic import Decision
from eventsourcing.sqlite import SQLiteTrackingRecorder
from examples.contentmanagement.domainmodel import Page
from examples.contentmanagement.utils import apply_diff
from examples.ftscontentmanagement.persistence import AbstractFtsRecorder, PageInfo
from examples.ftscontentmanagement.postgres import PostgresFtsRecorder
from examples.ftscontentmanagement.sqlite import SQLiteFtsRecorder

if TYPE_CHECKING:
    from collections.abc import Sequence

    from eventsourcing.persistence.common import TrackingInfo


class AbstractFtsTrackingRecorder(AbstractFtsRecorder, AbstractTrackingRecorder, ABC):
    @abstractmethod
    def insert_pages_with_tracking(
        self, pages: Sequence[PageInfo], tracking: TrackingInfo
    ) -> None:
        pass

    @abstractmethod
    def update_pages_with_tracking(
        self, pages: Sequence[PageInfo], tracking: TrackingInfo
    ) -> None:
        pass


class FtsPolicy(
    TrackingRecorderPolicy[Streamed[Decision], AbstractFtsTrackingRecorder]
):
    default_context_name = "FtsProjection"

    @override
    def process_event(
        self, envelope: Streamed[Decision], tracking: TrackingInfo
    ) -> None:
        match envelope.decision:
            case Page.Created(title=title, slug=slug, body=body):
                new_page = PageInfo(
                    id=envelope.stream_id,
                    title=title,
                    slug=slug,
                    body=body,
                )
                self.read_model.insert_pages_with_tracking([new_page], tracking)
            case Page.BodyUpdated(diff=diff):
                old_page = self.read_model.select_page(envelope.stream_id)
                new_page = PageInfo(
                    id=envelope.stream_id,
                    slug=old_page.slug,
                    title=old_page.title,
                    body=apply_diff(old_page.body, diff),
                )
                self.read_model.update_pages_with_tracking([new_page], tracking)
            case _:
                self.read_model.insert_tracking_info(tracking)


class PostgresFtsTrackingRecorder(
    AbstractFtsTrackingRecorder, PostgresFtsRecorder, PostgresTrackingRecorder
):
    @override
    def insert_pages_with_tracking(
        self, pages: Sequence[PageInfo], tracking: TrackingInfo
    ) -> None:
        with self.datastore.transaction(commit=True) as curs:
            self._insert_pages(curs, pages)
            self._insert_tracking_info(curs, tracking)

    @override
    def update_pages_with_tracking(
        self, pages: Sequence[PageInfo], tracking: TrackingInfo
    ) -> None:
        with self.datastore.transaction(commit=True) as curs:
            self._update_pages(curs, pages)
            self._insert_tracking_info(curs, tracking)


class SQLiteFtsTrackingRecorder(
    AbstractFtsTrackingRecorder, SQLiteFtsRecorder, SQLiteTrackingRecorder
):
    @override
    def insert_pages_with_tracking(
        self, pages: Sequence[PageInfo], tracking: TrackingInfo
    ) -> None:
        with self.datastore.transaction(commit=True) as curs:
            self._insert_pages(curs, pages)
            self._insert_tracking_info(curs, tracking)

    @override
    def update_pages_with_tracking(
        self, pages: Sequence[PageInfo], tracking: TrackingInfo
    ) -> None:
        with self.datastore.transaction(commit=True) as curs:
            self._update_pages(curs, pages)
            self._insert_tracking_info(curs, tracking)
