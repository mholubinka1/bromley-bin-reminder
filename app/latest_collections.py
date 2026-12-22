from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from collection import WasteCollection
from reminder import CollectionSource
from subscription import GardenWasteSubscription


@dataclass(frozen=True)
class Reading:
    collections: tuple[WasteCollection, ...]
    fetched_at: datetime

    def next_collection(self, now: datetime) -> list[WasteCollection]:
        """The collections on the next collection date, in the page's order, if any."""
        today = now.date()
        upcoming = [
            c for c in self.collections if c.next_collection_date.date() >= today
        ]
        next_date = min((c.next_collection_date.date() for c in upcoming), default=None)
        return [c for c in upcoming if c.next_collection_date.date() == next_date]


class LatestCollections:
    """A CollectionSource that remembers what it last read."""

    def __init__(self, source: CollectionSource, clock: Callable[[], datetime]) -> None:
        self._source = source
        self._clock = clock
        self._reading: Reading | None = None

    @property
    def reading(self) -> Reading | None:
        return self._reading

    def get_upcoming_collections(self) -> list[WasteCollection]:
        collections = self._source.get_upcoming_collections()
        self._reading = Reading(tuple(collections), self._clock())
        return collections

    def get_garden_waste_subscription(self) -> GardenWasteSubscription | None:
        return self._source.get_garden_waste_subscription()
