from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from enterprise_bi_discovery.normalization.metadata import (
    Asset,
    Relationship,
)


class CollectionStatus(StrEnum):
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"
    NOT_SUPPORTED = "not_supported"


@dataclass(frozen=True)
class ScopeResult:
    scope: str
    status: CollectionStatus
    collected_count: int
    message: str = ""

    def __post_init__(self) -> None:
        if self.collected_count < 0:
            raise ValueError("Collected count cannot be negative")


@dataclass(frozen=True)
class DiscoveryResult:
    platform: str
    instance: str
    assets: tuple[Asset, ...]
    relationships: tuple[Relationship, ...]
    scopes: tuple[ScopeResult, ...]

    @property
    def is_complete(self) -> bool:
        return bool(self.scopes) and all(
            scope.status == CollectionStatus.COMPLETE for scope in self.scopes
        )

    @property
    def unresolved_asset_ids(self) -> set[str]:
        known = {asset.asset_id for asset in self.assets}
        referenced = {
            endpoint
            for relation in self.relationships
            for endpoint in (relation.source_id, relation.target_id)
        }
        return referenced - known


class Connector(Protocol):
    platform: str
    instance: str

    def discover(
        self,
        scopes: tuple[str, ...],
    ) -> DiscoveryResult: ...
