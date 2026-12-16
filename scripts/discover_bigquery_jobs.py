import argparse
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from google.api_core.exceptions import GoogleAPICallError
from google.cloud import bigquery

PROJECTS = [
    "veloriax-habitat-lab",
    "veloriax-looker",
]


def serialize_job(job) -> dict:
    started = job.started
    ended = job.ended

    duration = (ended - started).total_seconds() if started and ended else None

    references = getattr(job, "referenced_tables", None)
    destination = getattr(job, "destination", None)

    if job.error_result:
        outcome = "FAILED"
    elif job.state == "DONE":
        outcome = "DONE_NO_ERROR_REPORTED"
    else:
        outcome = job.state

    return {
        "project": job.project,
        "job_id": job.job_id,
        "location": job.location,
        "job_type": type(job).__name__,
        "statement_type": getattr(job, "statement_type", None),
        "parent_job_id": getattr(job, "parent_job_id", None),
        "state": job.state,
        "outcome": outcome,
        "created_at": job.created,
        "started_at": started,
        "ended_at": ended,
        "duration_seconds": duration,
        "bytes_processed": getattr(job, "total_bytes_processed", None),
        "bytes_billed": getattr(job, "total_bytes_billed", None),
        "slot_millis": getattr(job, "slot_millis", None),
        "cache_hit": getattr(job, "cache_hit", None),
        "source_tables": ([str(ref) for ref in references] if references is not None else None),
        "destination_table": str(destination) if destination else None,
        "error_reason": (job.error_result.get("reason") if job.error_result else None),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--limit", type=int, default=2000)
    args = parser.parse_args()

    if args.days < 1 or args.limit < 1:
        parser.error("Days and limit must be positive")

    start = perf_counter()
    until = datetime.now(UTC)
    since = until - timedelta(days=args.days)

    results = []
    scopes = []

    for project in PROJECTS:
        client = bigquery.Client(project=project)
        jobs = []
        status = "COMPLETE"
        error_type = None

        print(f"\nProject: {project}")
        print("-" * 50)

        try:
            iterator = client.list_jobs(
                all_users=True,
                min_creation_time=since,
                max_creation_time=until,
                max_results=args.limit + 1,
            )

            for job in iterator:
                if len(jobs) >= args.limit:
                    status = "TRUNCATED"
                    break

                jobs.append(serialize_job(job))

        except GoogleAPICallError as exc:
            status = "PARTIAL" if jobs else "FAILED"
            error_type = type(exc).__name__

        finally:
            client.close()

        outcomes = Counter(job["outcome"] for job in jobs)

        print(f"Jobs collected       : {len(jobs)}")
        print(f"Failed jobs          : {outcomes['FAILED']}")
        print(f"Duration available   : {sum(j['duration_seconds'] is not None for j in jobs)}")
        print(f"Source refs available: {sum(j['source_tables'] is not None for j in jobs)}")
        print(f"Scope status         : {status}")

        scopes.append(
            {
                "project": project,
                "status": status,
                "count": len(jobs),
                "error_type": error_type,
            }
        )

        results.extend(jobs)

    output = Path("data/normalized/bigquery_jobs") / str(uuid4())
    output.mkdir(parents=True, exist_ok=False)

    duration = round(perf_counter() - start, 3)

    payload = {
        "window_start": since,
        "window_end": until,
        "duration_seconds": duration,
        "scopes": scopes,
        "jobs": results,
    }

    (output / "jobs.json").write_text(
        json.dumps(payload, indent=2, default=str),
        encoding="utf-8",
    )

    print("\n" + "-" * 50)
    print(f"Total jobs : {len(results)}")
    print(f"Duration   : {duration} seconds")
    print(f"Output     : {output}")


if __name__ == "__main__":
    main()
