import argparse
import json
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from google.api_core.exceptions import GoogleAPICallError
from google.cloud import bigquery
from sqlglot.errors import SqlglotError

from enterprise_bi_discovery.normalization.metadata import (
    Evidence,
    EvidenceMethod,
    Relationship,
    RelationType,
)
from enterprise_bi_discovery.parsers.sql_lineage import extract_table_refs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()

    assets = []

    for file in sorted(args.snapshot.glob("*.json")):
        payload = json.loads(file.read_text(encoding="utf-8"))
        assets.extend(payload.get("assets", []))

    if not assets:
        raise ValueError("No inventory assets found")

    catalog = {
        asset["native_id"]: asset for asset in assets if asset["asset_type"] in {"table", "view"}
    }

    views = [asset for asset in assets if asset["asset_type"] == "view"]

    if not views:
        raise ValueError("No views found")

    relationships = []
    unresolved = []
    errors = []
    analyzed = 0

    print("\nENTERPRISE BI DISCOVERY")
    print("BigQuery SQL Lineage")
    print("-" * 60)

    client = bigquery.Client(project=views[0]["native_id"].split(".")[0])

    try:
        for view in views:
            target = view["native_id"]
            project = target.split(".")[0]

            try:
                table = client.get_table(target)

                if table.view_use_legacy_sql:
                    raise ValueError("Legacy SQL not supported")

                sql = table.view_query or table.mview_query

                if not sql:
                    raise ValueError("SQL definition unavailable")

                references = extract_table_refs(sql, project)
                analyzed += 1

                for source in sorted(references):
                    if source not in catalog:
                        unresolved.append(
                            {
                                "source": source,
                                "target": target,
                            }
                        )
                        continue

                    relation = Relationship(
                        source_id=catalog[source]["asset_id"],
                        target_id=view["asset_id"],
                        relation_type=RelationType.FLOWS_TO,
                        evidence=(
                            Evidence(
                                source="BigQuery view definition",
                                reference=target,
                                method=EvidenceMethod.INFERRED,
                            ),
                        ),
                    )

                    relationships.append(asdict(relation))

                    print(f"{source} -> {target}")

            except (GoogleAPICallError, SqlglotError, ValueError) as exc:
                errors.append(
                    {
                        "view": target,
                        "error_type": type(exc).__name__,
                    }
                )
    finally:
        client.close()

    status = "PARTIAL" if errors or unresolved else "COMPLETE"

    result = {
        "status": status,
        "views_detected": len(views),
        "views_analyzed": analyzed,
        "relationships": relationships,
        "unresolved": unresolved,
        "errors": errors,
    }

    output = args.snapshot / "lineage" / str(uuid4())
    output.mkdir(parents=True, exist_ok=False)

    (output / "view_lineage.json").write_text(
        json.dumps(result, indent=2, default=str),
        encoding="utf-8",
    )

    print("-" * 60)
    print(f"Views detected       : {len(views)}")
    print(f"Views analyzed       : {analyzed}")
    print(f"Data flows           : {len(relationships)}")
    print(f"Unresolved sources   : {len(unresolved)}")
    print(f"Analysis errors      : {len(errors)}")
    print(f"Output               : {output}")
    print(f"Lineage status       : {status}")


if __name__ == "__main__":
    main()
