from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime


def request_json(base_url: str, path: str, sync_key: str, payload: dict | None = None) -> dict:
    data = None
    headers = {"X-CivicPulse-Sync-Key": sync_key}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(base_url.rstrip("/") + path, data=data, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {error.code}: {detail}") from error


def timestamp(value: str | None) -> datetime:
    if not value:
        return datetime.min
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def merge_workers(local: dict, deployed: dict) -> list[dict]:
    merged: dict[str, dict] = {}
    for worker in local.get("workers", []):
        merged[worker["email"].lower()] = worker
    for worker in deployed.get("workers", []):
        merged[worker["email"].lower()] = worker
    return list(merged.values())


def merge_reports(local: dict, deployed: dict) -> list[dict]:
    merged: dict[str, dict] = {}
    for report in local.get("reports", []):
        merged[report["report_id"]] = report
    for report in deployed.get("reports", []):
        existing = merged.get(report["report_id"])
        if existing is None or timestamp(report.get("updated_at")) >= timestamp(existing.get("updated_at")):
            merged[report["report_id"]] = report
    return list(merged.values())


def remap_worker_assignments(reports: list[dict], workers: list[dict], source: dict) -> None:
    source_workers = {worker["id"]: worker["email"].lower() for worker in source.get("workers", [])}
    worker_ids = {worker["email"].lower(): worker["id"] for worker in workers}
    for report in reports:
        old_id = report.get("assigned_worker_id")
        email = source_workers.get(old_id)
        if email and email in worker_ids:
            report["assigned_worker_id"] = worker_ids[email]


def main() -> int:
    parser = argparse.ArgumentParser(description="Bidirectionally synchronize CivicPulse local and deployed databases")
    parser.add_argument("--local", default="http://127.0.0.1:8000")
    parser.add_argument("--deployed", default="https://civicpulse-manik.fly.dev")
    parser.add_argument("--sync-key", default=os.getenv("CIVICPULSE_SYNC_KEY", ""))
    args = parser.parse_args()

    if not args.sync_key:
        print("Set CIVICPULSE_SYNC_KEY to the same value configured on local and deployed backends.", file=sys.stderr)
        return 2

    try:
        local = request_json(args.local, "/api/sync/export", args.sync_key)
        deployed = request_json(args.deployed, "/api/sync/export", args.sync_key)
    except Exception as error:
        print(f"Could not read sync data: {error}", file=sys.stderr)
        return 1

    workers = merge_workers(local, deployed)
    reports = merge_reports(local, deployed)

    remap_worker_assignments(reports, workers, local)
    remap_worker_assignments(reports, workers, deployed)

    merged = {"workers": workers, "reports": reports}
    try:
        local_result = request_json(args.local, "/api/sync/import", args.sync_key, merged)
        deployed_result = request_json(args.deployed, "/api/sync/import", args.sync_key, merged)
    except Exception as error:
        print(f"Could not write sync data: {error}", file=sys.stderr)
        return 1

    print(f"Sync complete: {len(workers)} workers, {len(reports)} reports")
    print(f"Local: {local_result}")
    print(f"Deployed: {deployed_result}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
