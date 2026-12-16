import json
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from google.cloud import bigquery

from enterprise_bi_discovery.connectors.bigquery.collector import (
    BigQueryConnector,
)

PROJECTS = (
    "veloriax-habitat-lab",
    "veloriax-looker",
)


def main() -> int:
    output = Path("data/normalized/bigquery") / str(uuid4())
    output.mkdir(parents=True, exist_ok=False)

    all_complete = True

    print("\nENTERPRISE BI DISCOVERY")
    print("BigQuery Metadata Inventory")
    print("-" * 50)

    for project in PROJECTS:
        client = bigquery.Client(project=project)

        try:
            result = BigQueryConnector(client, project).discover()
        finally:
            client.close()

        counts = Counter(asset.asset_type.value for asset in result.assets)

        print(f"\nProject: {project}")

        for asset_type, count in sorted(counts.items()):
            print(f"{asset_type:<20} : {count}")

        print(f"Total assets         : {len(result.assets)}")
        print(f"Relationships        : {len(result.relationships)}")
        print(f"Unresolved relations : {len(result.unresolved_asset_ids)}")
        print(f"Complete             : {result.is_complete}")

        for scope in result.scopes:
            print(f"Scope {scope.scope}: {scope.status}")
            if scope.message:
                print(scope.message)

        payload = asdict(result)
        payload["assets"] = [
            {**asdict(asset), "asset_id": asset.asset_id} for asset in result.assets
        ]

        destination = output / f"{project}.json"
        destination.write_text(
            json.dumps(payload, indent=2, default=str),
            encoding="utf-8",
        )

        all_complete = all_complete and result.is_complete

    print(f"\nOutput: {output}")
    print(f"Discovery status: {'COMPLETE' if all_complete else 'INCOMPLETE'}")

    return 0 if all_complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
