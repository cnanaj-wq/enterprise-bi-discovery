import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from uuid import NAMESPACE_URL, uuid5


class AssetType(StrEnum):
    REPORT = "report"
    DASHBOARD = "dashboard"
    PAGE = "page"
    VISUAL = "visual"
    KPI = "kpi"
    DATASET = "dataset"
    TABLE = "table"
    COLUMN = "column"
    VIEW = "view"
    JOB = "job"
    FLOW = "flow"
    PROGRAM = "program"
    SCHEDULE = "schedule"
    MODEL = "model"
    CONNECTION = "connection"
    FOLDER = "folder"
    USER = "user"
    GROUP = "group"


class RelationType(StrEnum):
    FLOWS_TO = "flows_to"
    CONTAINS = "contains"
    USES = "uses"
    TRIGGERS = "triggers"
    OWNS = "owns"
    GRANTS_ACCESS_TO = "grants_access_to"


class EvidenceMethod(StrEnum):
    OBSERVED = "observed"
    INFERRED = "inferred"
    DECLARED = "declared"


@dataclass(frozen=True)
class Evidence:
    source: str
    reference: str
    method: EvidenceMethod
    collected_at: datetime = field(default_factory=lambda: datetime.now(UTC))


@dataclass(frozen=True)
class Asset:
    platform: str
    instance: str
    native_id: str
    asset_type: AssetType
    name: str
    created_at: datetime | None = None
    modified_at: datetime | None = None
    properties: dict[str, str | int | bool | None] = field(default_factory=dict, compare=False)

    def __post_init__(self) -> None:
        for value in (self.platform, self.instance, self.native_id, self.name):
            if not value.strip():
                raise ValueError("Asset identifiers and name must not be empty")

    @property
    def asset_id(self) -> str:
        identity = json.dumps(
            [
                self.platform,
                self.instance,
                self.asset_type.value,
                self.native_id,
            ],
            separators=(",", ":"),
        )
        return str(uuid5(NAMESPACE_URL, identity))


@dataclass(frozen=True)
class Relationship:
    source_id: str
    target_id: str
    relation_type: RelationType
    evidence: tuple[Evidence, ...]

    def __post_init__(self) -> None:
        if not self.source_id.strip() or not self.target_id.strip():
            raise ValueError("Relationship endpoints must not be empty")

        if not self.evidence:
            raise ValueError("Relationship must have evidence")
