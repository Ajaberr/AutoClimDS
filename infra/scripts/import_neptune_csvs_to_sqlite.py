#!/usr/bin/env python3
"""
Import NASA/NOAA Dataset Nodes, Links & Edges from OpenCypher neptune_csvs/
into AutoClimDS's local SQLite knowledge graph (`climate_knowledge_graph.db`)
with an FTS5 full-text search index (`stored_datasets_fts`).

Enables $0/mo Neptune-free Scenario A parity across all ~106K NASA/NOAA datasets.

Usage:
  python infra/scripts/import_neptune_csvs_to_sqlite.py \
    --csv-dir C:/Users/ayon-/Desktop/autoclimds_s3_backup_2026-12/neptune_csvs \
    --db-path Agents/v3/Agents/climate_knowledge_graph.db \
    --with-links
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sqlite3
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

DEFAULT_EDGE_FILES = (
    ("haslink_edges.csv", "hasLink", "Link"),
    ("hasvariable_edges.csv", "hasVariable", "Variable"),
    ("hasdatacategory_edges.csv", "hasDataCategory", "DataCategory"),
    ("hastemporalextent_edges.csv", "hasTemporalExtent", "TemporalExtent"),
    ("hasspatialresolution_edges.csv", "hasSpatialResolution", "SpatialResolution"),
    ("hasorganization_edges.csv", "hasOrganization", "Organization"),
    ("hasproject_edges.csv", "hasProject", "Project"),
    ("hasstation_edges.csv", "hasStation", "Station"),
    ("haslocation_edges.csv", "hasLocation", "Location"),
    ("hasprocessinglevel_edges.csv", "hasProcessingLevel", "ProcessingLevel"),
)


def _ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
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
        """
    )
    conn.execute(
        """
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
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_ds_rel_dataset_id ON dataset_relationships (dataset_id)"
    )
    conn.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS stored_datasets_fts USING fts5(
            dataset_id UNINDEXED,
            title,
            short_name,
            keywords,
            data_center,
            tokenize='porter unicode61'
        )
        """
    )


def _open_csv(path: Path) -> Tuple[Optional[csv.DictReader], Optional[object]]:
    if not path.exists():
        return None, None
    csv.field_size_limit(min(sys.maxsize, 2**31 - 1))
    fh = path.open("r", encoding="utf-8", errors="replace", newline="")
    return csv.DictReader(fh), fh


def _load_link_urls(csv_dir: Path, max_links: Optional[int] = None) -> Dict[str, Dict[str, str]]:
    """Map link node ~id -> compact dict {url, link_rel, link_type, title}."""
    links: Dict[str, Dict[str, str]] = {}
    reader, fh = _open_csv(csv_dir / "link_nodes.csv")
    if reader is None or fh is None:
        return links
    try:
        for i, row in enumerate(reader):
            if max_links is not None and i >= max_links:
                break
            lid = (row.get("~id") or "").strip()
            url = (row.get("url") or "").strip()
            if lid and url:
                links[lid] = {
                    "url": url,
                    "rel": (row.get("link_rel") or "").strip(),
                    "type": (row.get("link_type") or "").strip(),
                    "title": (row.get("title") or "").strip(),
                }
    finally:
        fh.close()
    return links


def import_neptune_csvs(
    *,
    csv_dir: Path,
    db_path: Path,
    limit: Optional[int] = None,
    with_links: bool = False,
    with_edges: bool = False,
    max_edges_per_dataset: int = 20,
    rebuild_fts: bool = True,
) -> Dict[str, int]:
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    _ensure_schema(conn)

    dataset_nodes_path = csv_dir / "dataset_nodes.csv"
    reader, fh = _open_csv(dataset_nodes_path)
    if reader is None or fh is None:
        raise FileNotFoundError(f"Missing {dataset_nodes_path}")

    dataset_ids = set()
    rows_batch: List[tuple] = []
    fts_batch: List[tuple] = []
    imported_datasets = 0

    try:
        for i, row in enumerate(reader):
            if limit is not None and i >= limit:
                break
            ds_id = (row.get("~id") or "").strip()
            if not ds_id:
                continue
            dataset_ids.add(ds_id)
            title = (row.get("title") or "").strip()
            short_name = (row.get("short_name") or "").strip()
            data_center = (row.get("data_center") or row.get("archive_center") or "").strip()
            keywords = " ".join(
                part for part in (
                    (row.get("science_keywords") or "").strip(),
                    (row.get("keywords") or "").strip(),
                    (row.get("description") or "").strip()[:500],
                )
                if part
            )
            props = {
                k: v
                for k, v in row.items()
                if k not in ("~id", "~label", "links") and v not in (None, "")
            }
            raw_links = (row.get("links") or "").strip()
            links_json = raw_links if raw_links.startswith("[") else json.dumps([])
            labels_json = json.dumps([(row.get("~label") or "Dataset").strip()])
            rows_batch.append(
                (
                    ds_id,
                    title,
                    short_name,
                    json.dumps(props),
                    labels_json,
                    0,
                    json.dumps([]),
                    links_json,
                    now,
                    now,
                )
            )
            fts_batch.append((ds_id, title, short_name, keywords, data_center))
            imported_datasets += 1

            if len(rows_batch) >= 2000:
                conn.executemany(
                    """
                    INSERT OR IGNORE INTO stored_datasets
                    (dataset_id, title, short_name, dataset_properties, dataset_labels,
                     total_relationships, relationship_types, links, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows_batch,
                )
                rows_batch.clear()
                fts_batch.clear()
        if rows_batch:
            conn.executemany(
                """
                INSERT OR IGNORE INTO stored_datasets
                (dataset_id, title, short_name, dataset_properties, dataset_labels,
                 total_relationships, relationship_types, links, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_batch,
            )
    finally:
        fh.close()
    conn.commit()

    imported_links = 0
    if with_links:
        link_map = _load_link_urls(csv_dir)
        ds_links: Dict[str, List[Dict[str, str]]] = defaultdict(list)
        er, efh = _open_csv(csv_dir / "haslink_edges.csv")
        if er is not None and efh is not None:
            try:
                for row in er:
                    src = (row.get("~from") or "").strip()
                    dst = (row.get("~to") or "").strip()
                    if src in dataset_ids and dst in link_map and len(ds_links[src]) < 10:
                        ds_links[src].append(link_map[dst])
            finally:
                efh.close()
        update_batch = [
            (json.dumps(urls), now, ds_id) for ds_id, urls in ds_links.items()
        ]
        if update_batch:
            conn.executemany(
                "UPDATE stored_datasets SET links = ?, updated_at = ? WHERE dataset_id = ?",
                update_batch,
            )
            conn.commit()
        imported_links = sum(len(v) for v in ds_links.values())

    imported_edges = 0
    if with_edges:
        edge_counts: Dict[str, int] = defaultdict(int)
        rel_types_by_ds: Dict[str, set] = defaultdict(set)
        edge_batch: List[tuple] = []
        for filename, rel_type, target_label in DEFAULT_EDGE_FILES:
            er, efh = _open_csv(csv_dir / filename)
            if er is None or efh is None:
                continue
            try:
                for row in er:
                    src = (row.get("~from") or "").strip()
                    dst = (row.get("~to") or "").strip()
                    if src not in dataset_ids or not dst:
                        continue
                    if edge_counts[src] >= max_edges_per_dataset:
                        continue
                    edge_counts[src] += 1
                    rel_types_by_ds[src].add(rel_type)
                    edge_batch.append(
                        (src, rel_type, dst, json.dumps([target_label]), json.dumps({}), now)
                    )
                    imported_edges += 1
                    if len(edge_batch) >= 5000:
                        conn.executemany(
                            """
                            INSERT INTO dataset_relationships
                            (dataset_id, relationship_type, connected_id, connected_labels,
                             connected_properties, created_at)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            edge_batch,
                        )
                        edge_batch.clear()
            finally:
                efh.close()
        if edge_batch:
            conn.executemany(
                """
                INSERT INTO dataset_relationships
                (dataset_id, relationship_type, connected_id, connected_labels,
                 connected_properties, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                edge_batch,
            )
        meta_updates = [
            (edge_counts[ds_id], json.dumps(sorted(types)), now, ds_id)
            for ds_id, types in rel_types_by_ds.items()
        ]
        if meta_updates:
            conn.executemany(
                """
                UPDATE stored_datasets
                SET total_relationships = ?, relationship_types = ?, updated_at = ?
                WHERE dataset_id = ?
                """,
                meta_updates,
            )
        conn.commit()

    if rebuild_fts:
        conn.execute("DELETE FROM stored_datasets_fts")
        cur = conn.execute(
            "SELECT dataset_id, title, short_name, dataset_properties FROM stored_datasets"
        )
        fts_rows: List[tuple] = []
        for ds_id, title, short_name, props_raw in cur:
            try:
                props = json.loads(props_raw) if props_raw else {}
            except json.JSONDecodeError:
                props = {}
            keywords = " ".join(
                str(props.get(k, "") or "")
                for k in ("science_keywords", "keywords", "description")
            )[:1000]
            data_center = str(props.get("data_center") or props.get("archive_center") or "")
            fts_rows.append((ds_id, title or "", short_name or "", keywords, data_center))
            if len(fts_rows) >= 5000:
                conn.executemany(
                    "INSERT INTO stored_datasets_fts (dataset_id, title, short_name, keywords, data_center) VALUES (?, ?, ?, ?, ?)",
                    fts_rows,
                )
                fts_rows.clear()
        if fts_rows:
            conn.executemany(
                "INSERT INTO stored_datasets_fts (dataset_id, title, short_name, keywords, data_center) VALUES (?, ?, ?, ?, ?)",
                fts_rows,
            )
        conn.commit()

    total_stored = conn.execute("SELECT COUNT(*) FROM stored_datasets").fetchone()[0]
    total_fts = conn.execute("SELECT COUNT(*) FROM stored_datasets_fts").fetchone()[0]
    conn.close()
    return {
        "imported_datasets": imported_datasets,
        "imported_links": imported_links,
        "imported_edges": imported_edges,
        "total_stored_datasets": total_stored,
        "total_fts_rows": total_fts,
    }


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Import neptune_csvs/ into SQLite KG + FTS5.")
    parser.add_argument("--csv-dir", required=True, help="Path to neptune_csvs/ directory.")
    parser.add_argument("--db-path", default="Agents/v3/Agents/climate_knowledge_graph.db")
    parser.add_argument("--limit", type=int, default=None, help="Optional max dataset rows (for testing).")
    parser.add_argument("--with-links", action="store_true", help="Attach URLs from link_nodes.csv + haslink_edges.csv.")
    parser.add_argument("--with-edges", action="store_true", help="Import core edges into dataset_relationships.")
    parser.add_argument("--max-edges-per-dataset", type=int, default=20)
    args = parser.parse_args(list(argv) if argv is not None else None)

    stats = import_neptune_csvs(
        csv_dir=Path(args.csv_dir),
        db_path=Path(args.db_path),
        limit=args.limit,
        with_links=args.with_links,
        with_edges=args.with_edges,
        max_edges_per_dataset=args.max_edges_per_dataset,
    )
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
