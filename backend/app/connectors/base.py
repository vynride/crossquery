from abc import ABC, abstractmethod
from typing import Any, ClassVar

from app.models.catalog import CatalogFragment
from app.models.plan import Step
from app.models.results import QueryResult


class ConnectorError(RuntimeError):
    pass


class BaseConnector(ABC):
    """Common adaptor interface. One implementation per store kind."""

    kind: str = "base"
    capabilities_set: ClassVar[set[str]] = {"scan"}

    def __init__(self, name: str, config: dict[str, Any] | None = None) -> None:
        self.name = name
        self.config = config or {}

    @abstractmethod
    def test_connection(self) -> bool:
        """Return True if the store is reachable."""

    @abstractmethod
    def introspect(self) -> CatalogFragment:
        """Crawl the store and return a catalog fragment."""

    @abstractmethod
    def fetch(self, step: Step) -> QueryResult:
        """Execute a store-local base step and return rows."""

    @abstractmethod
    def explain(self, step: Step) -> str:
        """Return the native query text for a store-local base step."""

    def capabilities(self) -> set[str]:
        return set(self.capabilities_set)
