#!/usr/bin/env python3
"""
AutoClimDS AWS Backup, Export & Snapshot Verification Helper
============================================================

Supports safe off-AWS backups and Neptune Analytics exports prior to
decommissioning an AWS sandbox or migrating to a new AWS account:

1. Download & checksum-manifest S3 prefixes (`s3://autoclimds-simulation-kg/...`).
2. Optionally create a Neptune Analytics snapshot (`neptune-graph:CreateGraphSnapshot`).
3. Optionally trigger & poll a Neptune Analytics export (`neptune-graph:StartExportTask`).

Examples:
  # Backup public AutoClimDS S3 prefixes locally with a manifest
  python infra/scripts/export_and_backup.py --bucket autoclimds-simulation-kg --out-dir ./backup_2026-12 --no-sign-request

  # Trigger Neptune Analytics snapshot (requires AWS credentials with neptune-graph write)
  python infra/scripts/export_and_backup.py --snapshot-graph-id g-i89ayfy7d2 --snapshot-name autoclimds-final-2026-12

  # Trigger Neptune Analytics export to S3 CSV
  python infra/scripts/export_and_backup.py --export-graph-id g-i89ayfy7d2 --export-s3-uri s3://my-backup-bucket/neptune_export/ --role-arn arn:aws:iam::123456789012:role/NeptuneS3ImportRole
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_PREFIXES = (
    "neptune_csvs/",
    "NasaCMRData/",
    "NOAAData/",
    "CMIP6Data/",
    "ERA5Data/",
    "FloodNetData/",
    "FloodSimBenchData/",
    "MRMSData/",
    "US311Data/",
    "MLModel/",
    "StormEventsData/",
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def backup_s3_prefixes(
    *,
    bucket: str,
    prefixes: List[str],
    out_dir: Path,
    region: str = "us-east-2",
    no_sign_request: bool = False,
) -> Dict[str, Any]:
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    cfg = Config(signature_version=UNSIGNED) if no_sign_request else None
    s3 = boto3.client("s3", region_name=region, config=cfg)

    out_dir.mkdir(parents=True, exist_ok=True)
    paginator = s3.get_paginator("list_objects_v2")
    files_manifest: List[Dict[str, Any]] = []
    total_bytes = 0

    for prefix in prefixes:
        for page in paginator.paginate(Bucket=bucket, Prefix=prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                if key.endswith("/"):
                    continue
                local_path = out_dir / key
                local_path.parent.mkdir(parents=True, exist_ok=True)
                s3.download_file(bucket, key, str(local_path))
                size = local_path.stat().st_size
                total_bytes += size
                files_manifest.append({
                    "key": key,
                    "size_bytes": size,
                    "sha256": _sha256_file(local_path),
                })

    manifest = {
        "bucket": bucket,
        "region": region,
        "prefixes": prefixes,
        "file_count": len(files_manifest),
        "total_bytes": total_bytes,
        "files": files_manifest,
    }
    manifest_path = out_dir / "backup_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return {"manifest_path": str(manifest_path), "file_count": len(files_manifest), "total_bytes": total_bytes}


def create_neptune_snapshot(*, graph_id: str, snapshot_name: str, region: str = "us-east-2", wait: bool = True) -> Dict[str, Any]:
    import boto3

    ng = boto3.client("neptune-graph", region_name=region)
    resp = ng.create_graph_snapshot(graphIdentifier=graph_id, snapshotName=snapshot_name)
    snap_id = resp["id"]
    status = resp.get("status", "CREATING")
    while wait and status in ("CREATING", "PENDING"):
        time.sleep(20)
        info = ng.get_graph_snapshot(snapshotIdentifier=snap_id)
        status = info.get("status", status)
        print(f"[snapshot] {snap_id} status={status}", flush=True)
    return {"snapshot_id": snap_id, "snapshot_name": snapshot_name, "status": status}


def export_neptune_graph(
    *,
    graph_id: str,
    destination_s3_uri: str,
    role_arn: str,
    region: str = "us-east-2",
    export_format: str = "CSV",
    wait: bool = True,
) -> Dict[str, Any]:
    import boto3

    ng = boto3.client("neptune-graph", region_name=region)
    resp = ng.start_export_task(
        graphIdentifier=graph_id,
        roleArn=role_arn,
        destination=destination_s3_uri,
        format=export_format,
    )
    task_id = resp["taskId"]
    status = resp.get("status", "INITIALIZING")
    while wait and status in ("INITIALIZING", "EXPORTING", "ANALYZING_DATA"):
        time.sleep(20)
        info = ng.get_export_task(taskIdentifier=task_id)
        status = info.get("status", status)
        print(f"[export] {task_id} status={status}", flush=True)
    return {"task_id": task_id, "destination": destination_s3_uri, "status": status}


def _cli() -> None:
    parser = argparse.ArgumentParser(description="Backup S3 data & snapshot/export Neptune Analytics graphs.")
    parser.add_argument("--region", default="us-east-2")
    parser.add_argument("--bucket", default=None, help="S3 bucket to download locally")
    parser.add_argument("--prefixes", nargs="*", default=list(DEFAULT_PREFIXES))
    parser.add_argument("--out-dir", default=None, help="Local directory for S3 backup + manifest")
    parser.add_argument("--no-sign-request", action="store_true")
    parser.add_argument("--snapshot-graph-id", default=None)
    parser.add_argument("--snapshot-name", default=None)
    parser.add_argument("--export-graph-id", default=None)
    parser.add_argument("--export-s3-uri", default=None)
    parser.add_argument("--role-arn", default=None)
    parser.add_argument("--export-format", choices=["CSV", "PARQUET"], default="CSV")
    parser.add_argument("--no-wait", action="store_true")
    args = parser.parse_args()

    out: Dict[str, Any] = {}
    if args.bucket:
        if not args.out_dir:
            print("Error: --out-dir is required with --bucket.", file=sys.stderr)
            sys.exit(2)
        out["s3_backup"] = backup_s3_prefixes(
            bucket=args.bucket,
            prefixes=args.prefixes,
            out_dir=Path(args.out_dir),
            region=args.region,
            no_sign_request=args.no_sign_request,
        )
    if args.snapshot_graph_id:
        if not args.snapshot_name:
            print("Error: --snapshot-name is required with --snapshot-graph-id.", file=sys.stderr)
            sys.exit(2)
        out["neptune_snapshot"] = create_neptune_snapshot(
            graph_id=args.snapshot_graph_id,
            snapshot_name=args.snapshot_name,
            region=args.region,
            wait=not args.no_wait,
        )
    if args.export_graph_id:
        if not args.export_s3_uri or not args.role_arn:
            print("Error: --export-s3-uri and --role-arn are required with --export-graph-id.", file=sys.stderr)
            sys.exit(2)
        out["neptune_export"] = export_neptune_graph(
            graph_id=args.export_graph_id,
            destination_s3_uri=args.export_s3_uri,
            role_arn=args.role_arn,
            region=args.region,
            export_format=args.export_format,
            wait=not args.no_wait,
        )

    if not out:
        parser.print_help()
        sys.exit(1)
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    _cli()
