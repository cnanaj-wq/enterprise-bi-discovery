import pytest

from enterprise_bi_discovery.connectors.base import (
    CollectionStatus,
    DiscoveryResult,
    ScopeResult,
)


def test_complete_discovery() -> None:
    result = DiscoveryResult(
        "sas",
        "lab",
        (),
        (),
        (ScopeResult("reports", CollectionStatus.COMPLETE, 0),),
    )

    assert result.is_complete


def test_partial_discovery() -> None:
    result = DiscoveryResult(
        "sas",
        "lab",
        (),
        (),
        (
            ScopeResult("reports", CollectionStatus.COMPLETE, 12),
            ScopeResult("jobs", CollectionStatus.FAILED, 0),
        ),
    )

    assert not result.is_complete


def test_missing_scopes_are_not_complete() -> None:
    result = DiscoveryResult("sas", "lab", (), (), ())

    assert not result.is_complete


def test_negative_count_is_rejected() -> None:
    with pytest.raises(ValueError):
        ScopeResult("reports", CollectionStatus.COMPLETE, -1)
