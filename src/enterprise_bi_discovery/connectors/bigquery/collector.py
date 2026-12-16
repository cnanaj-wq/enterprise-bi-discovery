from google.api_core.exceptions import GoogleAPICallError, RetryError
from google.auth.exceptions import GoogleAuthError
from google.cloud import bigquery

from enterprise_bi_discovery.connectors.base import (
    CollectionStatus,
    DiscoveryResult,
    ScopeResult,
)
from enterprise_bi_discovery.normalization.metadata import (
    Asset,
    AssetType,
    Evidence,
    EvidenceMethod,
    Relationship,
    RelationType,
)

API_ERRORS = (GoogleAPICallError, RetryError, GoogleAuthError)


class BigQueryConnector:
    platform = "bigquery"

    def __init__(self, client: bigquery.Client, project: str) -> None:
        self.client = client
        self.instance = project

    def discover(
        self,
        scopes: tuple[str, ...] = ("catalog",),
    ) -> DiscoveryResult:
        assets: list[Asset] = []
        relationships: list[Relationship] = []
        errors: list[str] = []
        results: list[ScopeResult] = []

        if "catalog" in scopes:
            try:
                datasets = list(self.client.list_datasets(project=self.instance))
            except API_ERRORS as exc:
                results.append(
                    ScopeResult(
                        "catalog",
                        CollectionStatus.FAILED,
                        0,
                        type(exc).__name__,
                    )
                )
            else:
                for dataset in datasets:
                    dataset_id = f"{dataset.project}.{dataset.dataset_id}"

                    try:
                        detail = self.client.get_dataset(dataset.reference)
                    except API_ERRORS as exc:
                        detail = None
                        errors.append(f"get_dataset:{dataset_id}:{type(exc).__name__}")

                    dataset_asset = Asset(
                        self.platform,
                        self.instance,
                        dataset_id,
                        AssetType.DATASET,
                        dataset.dataset_id,
                        created_at=detail.created if detail else None,
                        modified_at=detail.modified if detail else None,
                        properties={
                            "location": detail.location if detail else None,
                        },
                    )
                    assets.append(dataset_asset)

                    try:
                        tables = list(self.client.list_tables(dataset.reference))
                    except API_ERRORS as exc:
                        errors.append(f"list_tables:{dataset_id}:{type(exc).__name__}")
                        continue

                    for item in tables:
                        table_id = f"{dataset_id}.{item.table_id}"

                        try:
                            table = self.client.get_table(item.reference)
                        except API_ERRORS as exc:
                            table = None
                            errors.append(f"get_table:{table_id}:{type(exc).__name__}")

                        asset_type = (
                            AssetType.VIEW
                            if item.table_type in {"VIEW", "MATERIALIZED_VIEW"}
                            else AssetType.TABLE
                        )

                        table_asset = Asset(
                            self.platform,
                            self.instance,
                            table_id,
                            asset_type,
                            item.table_id,
                            created_at=table.created if table else None,
                            modified_at=table.modified if table else None,
                            properties={
                                "table_type": item.table_type,
                                "row_count": table.num_rows if table else None,
                                "size_bytes": table.num_bytes if table else None,
                                "partitioned": (
                                    bool(table.time_partitioning or table.range_partitioning)
                                    if table
                                    else None
                                ),
                            },
                        )

                        assets.append(table_asset)
                        relationships.append(self._contains(dataset_asset, table_asset))

                        if table:
                            self._collect_columns(
                                table.schema,
                                table_asset,
                                table_id,
                                assets,
                                relationships,
                            )

                status = CollectionStatus.PARTIAL if errors else CollectionStatus.COMPLETE

                results.append(
                    ScopeResult(
                        "catalog",
                        status,
                        len(assets),
                        "; ".join(errors),
                    )
                )

        for scope in scopes:
            if scope != "catalog":
                results.append(ScopeResult(scope, CollectionStatus.NOT_SUPPORTED, 0))

        return DiscoveryResult(
            self.platform,
            self.instance,
            tuple(assets),
            tuple(relationships),
            tuple(results),
        )

    def _collect_columns(
        self,
        fields: list[bigquery.SchemaField],
        parent: Asset,
        prefix: str,
        assets: list[Asset],
        relationships: list[Relationship],
    ) -> None:
        for column in fields:
            native_id = f"{prefix}.{column.name}"

            asset = Asset(
                self.platform,
                self.instance,
                native_id,
                AssetType.COLUMN,
                column.name,
                properties={
                    "data_type": column.field_type,
                    "mode": column.mode,
                },
            )

            assets.append(asset)
            relationships.append(self._contains(parent, asset))

            if column.fields:
                self._collect_columns(
                    list(column.fields),
                    asset,
                    native_id,
                    assets,
                    relationships,
                )

    @staticmethod
    def _contains(parent: Asset, child: Asset) -> Relationship:
        return Relationship(
            parent.asset_id,
            child.asset_id,
            RelationType.CONTAINS,
            (
                Evidence(
                    source="bigquery",
                    reference=child.native_id,
                    method=EvidenceMethod.OBSERVED,
                ),
            ),
        )
