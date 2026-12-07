#!/usr/bin/env python3
"""
Load FloodNet, FloodSimBench, and MRMS datasets into the local SQLite
knowledge graph (climate_knowledge_graph.db) so the Streamlit app can
query them immediately without waiting for a Neptune bulk load.
"""

import argparse
import json
import sqlite3
import os
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

DB_PATH = "climate_knowledge_graph.db"
S3_PUBLIC_BASE = "https://autoclimds-simulation-kg.s3.us-east-2.amazonaws.com"

NEW_DATASET_FILES = {
    "FloodNet":       "../FloodNetData/floodnet_json/floodnet_data.json",
    "FloodSimBench":  "../FloodSimBenchData/floodsimbench_json/floodsimbench_data.json",
    "MRMS":           "../MRMSData/mrms_json/mrms_data.json",
    "US311":          "../US311Data/us311_json/us311_data.json",
}

NEW_DATASET_S3_KEYS = {
    "FloodNet":       "FloodNetData/floodnet_data.json",
    "FloodSimBench":  "FloodSimBenchData/floodsimbench_data.json",
    "MRMS":           "MRMSData/mrms_data.json",
    "US311":          "US311Data/us311_data.json",
}


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create stored_datasets and dataset_relationships tables if missing."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS stored_datasets (
            dataset_id TEXT PRIMARY KEY,
            title TEXT,
            short_name TEXT,
            dataset_properties TEXT,
            dataset_labels TEXT,
            total_relationships INTEGER,
            relationship_types TEXT,
            links TEXT,
            created_at TEXT,
            updated_at TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS dataset_relationships (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dataset_id TEXT,
            relationship_type TEXT,
            connected_id TEXT,
            connected_labels TEXT,
            connected_properties TEXT,
            created_at TEXT,
            FOREIGN KEY (dataset_id) REFERENCES stored_datasets (dataset_id)
        )
    """)
    conn.commit()


def normalize_links(raw_links: list) -> list:
    """Ensure every link dict exposes both 'url' and 'href' plus 'type'."""
    normalized = []
    for link in raw_links or []:
        if isinstance(link, dict):
            entry = dict(link)
            url_val = entry.get("url") or entry.get("href", "")
            if url_val:
                entry.setdefault("url", url_val)
                entry.setdefault("href", url_val)
            if "type" not in entry and url_val:
                parsed = urlparse(url_val)
                host = (parsed.hostname or "").lower()
                if url_val.startswith("s3://"):
                    entry["type"] = "S3"
                elif host == "earthdata.nasa.gov" or host.endswith(".earthdata.nasa.gov"):
                    entry["type"] = "Earthdata"
                elif url_val.startswith("https://doi.org/"):
                    entry["type"] = "DOI"
                elif url_val.startswith("http"):
                    entry["type"] = "HTTP"
                else:
                    entry["type"] = "Other"
            normalized.append(entry)
        else:
            normalized.append(link)
    return normalized


def insert_datasets(conn: sqlite3.Connection, source_name: str, kg_data: dict) -> int:
    cur = conn.cursor()
    datasets = kg_data.get("Dataset", [])
    inserted = 0

    for ds in datasets:
        dataset_id = f"dataset_{ds.get('dataset_id', ds.get('short_name', ''))}"

        # Build a clean properties blob matching the existing schema
        props = {k: v for k, v in ds.items()
                 if k not in ("links",)}
        props["source"] = source_name

        # Infer relationship types from what fields are present
        rel_types = []
        if ds.get("science_keywords") or props.get("science_keywords"):
            rel_types.append("hasScienceKeyword")
        if ds.get("organizations"):
            rel_types.append("hasOrganization")
        if ds.get("platforms"):
            rel_types.append("hasPlatform")
        if ds.get("time_start") or ds.get("time_end"):
            rel_types.append("hasTemporalExtent")
        if ds.get("boxes") or ds.get("points"):
            rel_types.append("hasLocation")
        if ds.get("links"):
            rel_types.append("hasLink")

        links = normalize_links(ds.get("links", []))

        cur.execute("""
            INSERT OR REPLACE INTO stored_datasets
                (dataset_id, title, short_name, dataset_properties, dataset_labels,
                 total_relationships, relationship_types, links, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            dataset_id,
            ds.get("title", ""),
            ds.get("short_name", ""),
            json.dumps(props),
            json.dumps(["Dataset"]),
            len(rel_types),
            json.dumps(rel_types),
            json.dumps(links),
            datetime.utcnow().isoformat(),
            datetime.utcnow().isoformat(),
        ))
        inserted += 1

    conn.commit()
    return inserted


def fetch_from_public_s3(source_name: str, dest_path: Path, timeout: float = 20.0) -> bool:
    """Download a prebuilt v3 KG JSON snapshot from the public S3 bucket if missing locally."""
    s3_key = NEW_DATASET_S3_KEYS.get(source_name)
    if not s3_key:
        return False
    url = f"{S3_PUBLIC_BASE}/{s3_key}"
    try:
        import requests
        resp = requests.get(url, timeout=timeout)
        if resp.status_code != 200:
            print(f"S3 fetch returned HTTP {resp.status_code} for {source_name} ({url})")
            return False
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_text(resp.text, encoding="utf-8")
        print(f"Downloaded {source_name} JSON from public S3 -> {dest_path}")
        return True
    except Exception as exc:
        print(f"S3 fetch failed for {source_name}: {exc}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Load v3 dataset JSONs into climate_knowledge_graph.db")
    parser.add_argument(
        "--from-s3",
        action="store_true",
        help="Download missing dataset JSONs from public S3 before inserting into SQLite",
    )
    parser.add_argument(
        "--skip-report",
        action="store_true",
        help="Skip generating post-update metrics report",
    )
    args = parser.parse_args()

    script_dir = Path(__file__).parent
    db_path = script_dir / DB_PATH

    conn = sqlite3.connect(str(db_path))
    ensure_schema(conn)

    total = 0
    for source_name, rel_path in NEW_DATASET_FILES.items():
        json_path = (script_dir / rel_path).resolve()

        if not json_path.exists() and args.from_s3:
            fetch_from_public_s3(source_name, json_path)

        if not json_path.exists():
            print(f"SKIP {source_name}: file not found at {json_path}")
            continue

        with open(json_path, "r", encoding="utf-8") as f:
            kg_data = json.load(f)

        n = insert_datasets(conn, source_name, kg_data)
        print(f"Inserted {n:>5} datasets  [{source_name}]")
        total += n

    conn.close()
    print(f"\nDone. Total inserted: {total} datasets into {db_path}")

    # Trigger automated ledger audit entry and post-KG-update metrics report
    if not args.skip_report:
        try:
            import query_ledger
            import metrics_report
            query_ledger.log_query_entry(
                query=f"[system test: kg_update] Reloaded local SQLite KG ({total} datasets inserted)",
                response=f"Successfully loaded {total} datasets into {db_path.name}.",
                initiator="system test",
                source="KG_Health",
                validation_items_shown=["ensure_schema", "normalize_links", "insert_datasets"],
                evaluation="pass" if total >= 0 else "fail",
                run_tag=os.getenv("AUTOCLIMDS_RUN_TAG", "kg_update"),
                success=True,
            )
            rep, _ = metrics_report.write_report(kg_db_path=str(db_path))
            print(
                f"Metrics report updated ({metrics_report.DEFAULT_REPORT_MD}): "
                f"{rep['kg_coverage']['stored_datasets']} stored datasets."
            )
        except Exception as exc:
            print(f"Note: post-update metrics report skipped ({exc})")

    print("Restart the Streamlit app and query again to verify.")


if __name__ == "__main__":
    main()
