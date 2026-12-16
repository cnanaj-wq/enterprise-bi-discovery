import pytest

from enterprise_bi_discovery.normalization.metadata import (
    Asset,
    AssetType,
    Evidence,
    EvidenceMethod,
    Relationship,
    RelationType,
)


def test_asset_id_is_stable() -> None:
    first = Asset("sas", "prod", "001", AssetType.REPORT, "Finance")
    second = Asset("sas", "prod", "001", AssetType.REPORT, "Finance")

    assert first.asset_id == second.asset_id


def test_platforms_have_distinct_ids() -> None:
    sas = Asset("sas", "prod", "001", AssetType.REPORT, "Finance")
    qlik = Asset("qlik", "prod", "001", AssetType.REPORT, "Finance")

    assert sas.asset_id != qlik.asset_id


def test_instances_have_distinct_ids() -> None:
    dev = Asset("sas", "dev", "001", AssetType.REPORT, "Finance")
    prod = Asset("sas", "prod", "001", AssetType.REPORT, "Finance")

    assert dev.asset_id != prod.asset_id


def test_rename_preserves_asset_id() -> None:
    old = Asset("sas", "prod", "001", AssetType.REPORT, "Finance")
    new = Asset("sas", "prod", "001", AssetType.REPORT, "Finance 2026")

    assert old.asset_id == new.asset_id


def test_empty_native_id_is_rejected() -> None:
    with pytest.raises(ValueError):
        Asset("sas", "prod", "", AssetType.REPORT, "Finance")


def test_relationship_requires_evidence() -> None:
    with pytest.raises(ValueError):
        Relationship("source", "target", RelationType.FLOWS_TO, ())


def test_relationship_with_evidence() -> None:
    evidence = Evidence(
        source="bigquery",
        reference="job-001",
        method=EvidenceMethod.OBSERVED,
    )

    relation = Relationship(
        source_id="source",
        target_id="target",
        relation_type=RelationType.FLOWS_TO,
        evidence=(evidence,),
    )

    assert relation.evidence[0].method == EvidenceMethod.OBSERVED
