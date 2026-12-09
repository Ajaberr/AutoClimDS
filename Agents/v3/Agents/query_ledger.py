#!/usr/bin/env python3
"""
Query-Level Ledger for AutoClimDS
=================================

Tracks every user, developer/tester, and automated system-test query in a
structured SQLite database (`query_ledger.db` by default, overrideable via
`AUTOCLIMDS_LEDGER_DB`).

Required fields captured per entry:
- query, response, validation_items_shown, evaluation, user_feedback
- ticket_status (`none` | `open` | `closed`) + ticket_comment
- initiator (`developer/tester` | `system test` | `real user`)
- source, model_id, run_tag, commit_sha, response_time_sec, success, link stats
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import subprocess
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

VALID_INITIATORS = ("developer/tester", "system test", "real user")
VALID_TICKET_STATUSES = ("none", "open", "closed")

_HERE = Path(__file__).resolve().parent
DEFAULT_LEDGER_DB = str(_HERE / "query_ledger.db")
DEFAULT_SAMPLE_JSONL = str(_HERE / "sample_query_ledger.jsonl")
_INITIALIZED_DBS: set[str] = set()


def get_ledger_db_path(db_path: Optional[str] = None) -> str:
    """Resolve active SQLite ledger database path."""
    if db_path:
        return str(db_path)
    env_path = os.getenv("AUTOCLIMDS_LEDGER_DB")
    if env_path:
        return env_path
    data_dir = os.getenv("AUTO_CLIM_DATA_DIR")
    if data_dir and data_dir != ".":
        return os.path.join(data_dir, "query_ledger.db")
    return DEFAULT_LEDGER_DB


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@lru_cache(maxsize=1)
def _current_commit_sha() -> str:
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(_HERE),
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3,
        ).strip()
        return out or "unknown"
    except Exception:
        return "unknown"


def _ensure_parent_dir(path_str: str) -> None:
    parent = os.path.dirname(os.path.abspath(path_str))
    if parent:
        os.makedirs(parent, exist_ok=True)


def init_ledger(db_path: Optional[str] = None) -> str:
    """Initialize SQLite query ledger schema and indexes if missing."""
    target = get_ledger_db_path(db_path)
    abs_target = os.path.abspath(target)
    if abs_target in _INITIALIZED_DBS and os.path.exists(target):
        return target
    _ensure_parent_dir(target)
    conn = sqlite3.connect(target, timeout=30.0)
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS query_ledger (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                entry_uuid TEXT UNIQUE NOT NULL,
                timestamp TEXT NOT NULL,
                session_id TEXT,
                user_email TEXT,
                initiator TEXT NOT NULL CHECK(initiator IN ('developer/tester', 'system test', 'real user')),
                source TEXT NOT NULL DEFAULT 'General',
                model_id TEXT,
                run_tag TEXT,
                commit_sha TEXT,
                query TEXT NOT NULL,
                response TEXT,
                validation_items_shown TEXT DEFAULT '[]',
                evaluation TEXT DEFAULT 'pending_review',
                evaluation_notes TEXT DEFAULT '',
                user_feedback TEXT DEFAULT '',
                ticket_status TEXT NOT NULL DEFAULT 'none' CHECK(ticket_status IN ('none', 'open', 'closed')),
                ticket_comment TEXT DEFAULT '',
                response_time_sec REAL DEFAULT 0.0,
                success INTEGER NOT NULL DEFAULT 1,
                error_message TEXT DEFAULT '',
                links_checked INTEGER DEFAULT 0,
                links_reachable INTEGER DEFAULT 0,
                input_tokens INTEGER DEFAULT 0,
                output_tokens INTEGER DEFAULT 0,
                total_tokens INTEGER DEFAULT 0,
                cost_usd REAL DEFAULT 0.0,
                a1_f1 REAL DEFAULT NULL,
                a2_score REAL DEFAULT NULL,
                a3_results_score REAL DEFAULT NULL,
                a3_conclusions_score REAL DEFAULT NULL,
                a3_numbers_score REAL DEFAULT NULL,
                combined_quality_score REAL DEFAULT NULL,
                log_check_status TEXT DEFAULT '',
                metadata_json TEXT DEFAULT '{}'
            )
            """
        )
        # Migrate existing query_ledger.db files smoothly
        existing_cols = {
            r[1] for r in conn.execute("PRAGMA table_info(query_ledger)").fetchall()
        }
        for col_name, col_def in (
            ("input_tokens", "INTEGER DEFAULT 0"),
            ("output_tokens", "INTEGER DEFAULT 0"),
            ("total_tokens", "INTEGER DEFAULT 0"),
            ("cost_usd", "REAL DEFAULT 0.0"),
            ("a1_f1", "REAL DEFAULT NULL"),
            ("a2_score", "REAL DEFAULT NULL"),
            ("a3_results_score", "REAL DEFAULT NULL"),
            ("a3_conclusions_score", "REAL DEFAULT NULL"),
            ("a3_numbers_score", "REAL DEFAULT NULL"),
            ("combined_quality_score", "REAL DEFAULT NULL"),
            ("log_check_status", "TEXT DEFAULT ''"),
        ):
            if col_name not in existing_cols:
                conn.execute(f"ALTER TABLE query_ledger ADD COLUMN {col_name} {col_def}")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_initiator ON query_ledger(initiator)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_source ON query_ledger(source)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_ticket ON query_ledger(ticket_status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_run_tag ON query_ledger(run_tag)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_ledger_ts ON query_ledger(timestamp)")
        conn.commit()
        _INITIALIZED_DBS.add(abs_target)
    finally:
        conn.close()
    return target


def estimate_bedrock_cost(model_id: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate USD cost for Bedrock Claude models from token counts."""
    in_tok = max(0, int(input_tokens or 0))
    out_tok = max(0, int(output_tokens or 0))
    mid = (model_id or "").lower()
    if "haiku" in mid:
        in_rate, out_rate = 0.80 / 1_000_000, 4.00 / 1_000_000
    elif "opus" in mid:
        in_rate, out_rate = 15.00 / 1_000_000, 75.00 / 1_000_000
    else:
        # Default Claude Sonnet 4 / 4.5 pricing ($3 / $15 per 1M tokens)
        in_rate, out_rate = 3.00 / 1_000_000, 15.00 / 1_000_000
    return round(in_tok * in_rate + out_tok * out_rate, 6)


_BADGE_PATTERN = re.compile(
    r"\[VALIDATION_BADGE\]\s*check=([^\s|]+)\s+status=([^\s|]+)(?:\s+detail=([^\r\n]+))?",
    re.IGNORECASE,
)


def parse_validation_badges(text: str) -> List[str]:
    """Extract structured `[VALIDATION_BADGE]` markers into normalized ledger badges."""
    badges: List[str] = []
    for chk, st, _detail in _BADGE_PATTERN.findall(text or ""):
        badges.append(f"verify:{chk.strip()}={st.strip().lower()}")
    return badges


def infer_source_and_validation(
    query: str,
    response: str,
    tool_events: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[str, List[str], int, int]:
    """
    Infer dataset/agent source, surfaced validation items, and link counts from
    the query, response, and captured tool execution events.
    """
    combined = f"{query or ''}\n{response or ''}".lower()
    tool_blob = json.dumps(tool_events or [], default=str).lower()
    haystack = f"{combined}\n{tool_blob}"

    source_rules = [
        ("FloodNet", (r"\bfloodnet\b", r"\bflood_depth\b", r"flood sensor")),
        ("FloodSimBench", (r"\bfloodsimbench\b", r"chrimerss/floodsimbench")),
        ("MRMS", (r"\bmrms\b", r"multi-radar", r"\bnssl\b", r"\bqpe\b")),
        ("US311", (r"\b(?:nyc|chicago|sf|austin|city|us)?\s*311\b", r"\bsocrata\b", r"service request")),
        ("FEMA", (r"\bfema\b", r"\bopenfema\b", r"disasternumber", r"disaster declarations")),
        ("ERA5", (r"\bera5\b", r"\bcdsapi\b", r"\bcopernicus\b", r"reanalysis-era5")),
        ("CMIP6", (r"\bcmip6\b", r"\besgf\b", r"\bssp245\b", r"\bssp585\b", r"\bcesm\b")),
        ("NASA_CMR", (r"\bnasa\b", r"\bcmr\b", r"\bearthdata\b", r"\bmodis\b", r"\bgoes\b", r"\blandsat\b", r"\bgrace\b")),
        ("NOAA", (r"\bnooa\b", r"\bnoaa\b", r"\bonestop\b", r"\bncdc\b", r"\bncei\b", r"\boisst\b", r"\bghcn\b", r"\bushcn\b", r"\bnclimgrid\b")),
        ("SemanticScholar", (r"semantic scholar", r"\barxiv\b")),
        ("KG_Health", (r"knowledge graph", r"\bneptune\b", r"\bopencypher\b", r"climate_knowledge_graph")),
    ]
    inferred_source = "General"
    for label, patterns in source_rules:
        if any(re.search(pat, haystack) for pat in patterns):
            inferred_source = label
            break

    validation_items: List[str] = []
    validation_items.extend(parse_validation_badges(response or ""))
    for ev in tool_events or []:
        tname = str(ev.get("tool", "")).strip()
        if tname:
            validation_items.append(f"tool:{tname}")
        out = str(ev.get("output", ""))
        validation_items.extend(parse_validation_badges(out))
        if "verify" in tname.lower() or "verification" in out.lower():
            validation_items.append("verification_agent_checked")

    validation_patterns = [
        ("url_integrity_checked", r"https?://[^\s\)\"']+"),
        ("fema_deduplication_checked", r"disasternumber|deduplicat"),
        ("schema_or_netcdf_validated", r"\.nc\b|netcdf|xarray|dataframe|schema"),
        ("verification_summary_shown", r"key insights|validation|verified|verification"),
        ("file_artifact_generated", r"\.(?:csv|png|pdf|nc|grib|geojson|zip)\b"),
    ]
    for badge, pattern in validation_patterns:
        if re.search(pattern, combined):
            validation_items.append(badge)

    # Deduplicate while preserving order
    seen = set()
    dedup_items: List[str] = []
    for item in validation_items:
        if item not in seen:
            seen.add(item)
            dedup_items.append(item)

    urls = re.findall(r"https?://[^\s\)\"'>]+", response or "")
    links_checked = len(set(urls))
    # Assume surfaced links are unprobed at chat time unless explicitly verified
    links_reachable = links_checked if "verified" in combined or "200" in combined else 0
    return inferred_source, dedup_items, links_checked, links_reachable


def log_query_entry(
    *,
    query: str,
    response: str = "",
    initiator: str = "real user",
    source: str = "General",
    validation_items_shown: Optional[List[str]] = None,
    evaluation: str = "pending_review",
    evaluation_notes: str = "",
    user_feedback: str = "",
    ticket_status: str = "none",
    ticket_comment: str = "",
    response_time_sec: float = 0.0,
    success: bool = True,
    error_message: str = "",
    links_checked: int = 0,
    links_reachable: int = 0,
    input_tokens: int = 0,
    output_tokens: int = 0,
    total_tokens: Optional[int] = None,
    cost_usd: Optional[float] = None,
    a1_f1: Optional[float] = None,
    a2_score: Optional[float] = None,
    a3_results_score: Optional[float] = None,
    a3_conclusions_score: Optional[float] = None,
    a3_numbers_score: Optional[float] = None,
    combined_quality_score: Optional[float] = None,
    log_check_status: str = "",
    session_id: str = "",
    user_email: str = "",
    model_id: str = "",
    run_tag: str = "",
    commit_sha: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None,
    entry_uuid: Optional[str] = None,
    timestamp: Optional[str] = None,
    db_path: Optional[str] = None,
) -> str:
    """Insert or replace one entry in the query-level ledger and return its entry_uuid."""
    if initiator not in VALID_INITIATORS:
        raise ValueError(f"Invalid initiator '{initiator}'. Must be one of {VALID_INITIATORS}.")
    if ticket_status not in VALID_TICKET_STATUSES:
        raise ValueError(f"Invalid ticket_status '{ticket_status}'. Must be one of {VALID_TICKET_STATUSES}.")

    target = init_ledger(db_path)
    eid = entry_uuid or str(uuid.uuid4())
    ts = timestamp or _utc_now_iso()
    sha = commit_sha if commit_sha is not None else _current_commit_sha()
    val_json = json.dumps(validation_items_shown or [])
    meta_json = json.dumps(metadata or {}, default=str)
    resolved_model = model_id or os.getenv("BEDROCK_MODEL_ID", "us.anthropic.claude-sonnet-4-5-20250929-v1:0")
    in_tok = int(input_tokens or 0)
    out_tok = int(output_tokens or 0)
    tot_tok = int(total_tokens) if total_tokens is not None else (in_tok + out_tok)
    calc_cost = float(cost_usd) if cost_usd is not None else estimate_bedrock_cost(resolved_model, in_tok, out_tok)

    conn = sqlite3.connect(target, timeout=30.0)
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO query_ledger (
                entry_uuid, timestamp, session_id, user_email, initiator, source,
                model_id, run_tag, commit_sha, query, response, validation_items_shown,
                evaluation, evaluation_notes, user_feedback, ticket_status, ticket_comment,
                response_time_sec, success, error_message, links_checked, links_reachable,
                input_tokens, output_tokens, total_tokens, cost_usd,
                a1_f1, a2_score, a3_results_score, a3_conclusions_score, a3_numbers_score,
                combined_quality_score, log_check_status, metadata_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                eid,
                ts,
                session_id or "",
                user_email or "",
                initiator,
                source or "General",
                resolved_model,
                run_tag or os.getenv("AUTOCLIMDS_RUN_TAG", "v3_default"),
                sha,
                query,
                response or "",
                val_json,
                evaluation or "pending_review",
                evaluation_notes or "",
                user_feedback or "",
                ticket_status,
                ticket_comment or "",
                float(response_time_sec or 0.0),
                1 if success else 0,
                error_message or "",
                int(links_checked or 0),
                int(links_reachable or 0),
                in_tok,
                out_tok,
                tot_tok,
                calc_cost,
                a1_f1,
                a2_score,
                a3_results_score,
                a3_conclusions_score,
                a3_numbers_score,
                combined_quality_score,
                log_check_status or "",
                meta_json,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return eid


def update_feedback(
    entry_uuid: str,
    *,
    user_feedback: Optional[str] = None,
    ticket_status: Optional[str] = None,
    ticket_comment: Optional[str] = None,
    evaluation: Optional[str] = None,
    evaluation_notes: Optional[str] = None,
    db_path: Optional[str] = None,
) -> bool:
    """Update feedback, ticket status, or evaluation fields for an existing ledger entry."""
    if ticket_status is not None and ticket_status not in VALID_TICKET_STATUSES:
        raise ValueError(f"Invalid ticket_status '{ticket_status}'. Must be one of {VALID_TICKET_STATUSES}.")

    target = init_ledger(db_path)
    updates: List[str] = []
    params: List[Any] = []

    if user_feedback is not None:
        updates.append("user_feedback = ?")
        params.append(user_feedback)
    if ticket_status is not None:
        updates.append("ticket_status = ?")
        params.append(ticket_status)
    if ticket_comment is not None:
        updates.append("ticket_comment = ?")
        params.append(ticket_comment)
    if evaluation is not None:
        updates.append("evaluation = ?")
        params.append(evaluation)
    if evaluation_notes is not None:
        updates.append("evaluation_notes = ?")
        params.append(evaluation_notes)

    if not updates:
        return False

    params.append(entry_uuid)
    conn = sqlite3.connect(target, timeout=30.0)
    try:
        cur = conn.execute(
            f"UPDATE query_ledger SET {', '.join(updates)} WHERE entry_uuid = ?",
            params,
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def _row_to_dict(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["validation_items_shown"] = json.loads(d.get("validation_items_shown") or "[]")
    except Exception:
        d["validation_items_shown"] = []
    try:
        d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
    except Exception:
        d["metadata"] = {}
    d["success"] = bool(d.get("success", 0))
    return d


def query_entries(
    *,
    initiator: Optional[str] = None,
    source: Optional[str] = None,
    ticket_status: Optional[str] = None,
    run_tag: Optional[str] = None,
    model_id: Optional[str] = None,
    evaluation: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = 500,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Retrieve filtered ledger entries sorted newest first."""
    target = init_ledger(db_path)
    clauses: List[str] = []
    params: List[Any] = []

    if initiator and initiator != "All":
        clauses.append("initiator = ?")
        params.append(initiator)
    if source and source != "All":
        clauses.append("source = ?")
        params.append(source)
    if ticket_status and ticket_status != "All":
        clauses.append("ticket_status = ?")
        params.append(ticket_status)
    if run_tag and run_tag != "All":
        clauses.append("run_tag = ?")
        params.append(run_tag)
    if model_id and model_id != "All":
        clauses.append("model_id = ?")
        params.append(model_id)
    if evaluation and evaluation != "All":
        clauses.append("evaluation = ?")
        params.append(evaluation)
    if search:
        clauses.append("(LOWER(query) LIKE ? OR LOWER(response) LIKE ? OR LOWER(ticket_comment) LIKE ?)")
        like = f"%{search.lower()}%"
        params.extend([like, like, like])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM query_ledger {where_sql} ORDER BY timestamp DESC, id DESC LIMIT ?"
    params.append(int(limit))

    conn = sqlite3.connect(target, timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(sql, params).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def summarize_ledger(
    entries: Optional[List[Dict[str, Any]]] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute aggregate counts, success rate, response times, and ticket metrics."""
    rows = entries if entries is not None else query_entries(limit=10000, db_path=db_path)
    total = len(rows)
    if total == 0:
        return {
            "total_queries": 0,
            "success_count": 0,
            "success_rate": 0.0,
            "avg_response_time_sec": 0.0,
            "median_response_time_sec": 0.0,
            "p95_response_time_sec": 0.0,
            "by_initiator": {},
            "by_source": {},
            "tickets_open": 0,
            "tickets_closed": 0,
            "links_checked": 0,
            "links_reachable": 0,
            "link_reachability_pct": 0.0,
            "total_input_tokens": 0,
            "total_output_tokens": 0,
            "total_tokens": 0,
            "total_cost_usd": 0.0,
        }

    latencies = sorted(float(r.get("response_time_sec") or 0.0) for r in rows)
    success_cnt = sum(1 for r in rows if r.get("success"))
    by_init: Dict[str, int] = {}
    by_src: Dict[str, int] = {}
    open_t = 0
    closed_t = 0
    l_chk = 0
    l_ok = 0
    in_tok_sum = 0
    out_tok_sum = 0
    tot_tok_sum = 0
    cost_sum = 0.0

    for r in rows:
        init = r.get("initiator", "real user")
        by_init[init] = by_init.get(init, 0) + 1
        src = r.get("source", "General")
        by_src[src] = by_src.get(src, 0) + 1
        if r.get("ticket_status") == "open":
            open_t += 1
        elif r.get("ticket_status") == "closed":
            closed_t += 1
        l_chk += int(r.get("links_checked") or 0)
        l_ok += int(r.get("links_reachable") or 0)
        in_tok_sum += int(r.get("input_tokens") or 0)
        out_tok_sum += int(r.get("output_tokens") or 0)
        tot_tok_sum += int(r.get("total_tokens") or 0)
        cost_sum += float(r.get("cost_usd") or 0.0)

    mid = len(latencies) // 2
    median = latencies[mid] if len(latencies) % 2 == 1 else (latencies[mid - 1] + latencies[mid]) / 2.0
    p95_idx = min(len(latencies) - 1, int(0.95 * (len(latencies) - 1)))

    return {
        "total_queries": total,
        "success_count": success_cnt,
        "success_rate": round(100.0 * success_cnt / total, 2),
        "avg_response_time_sec": round(sum(latencies) / total, 3),
        "median_response_time_sec": round(median, 3),
        "p95_response_time_sec": round(latencies[p95_idx], 3),
        "by_initiator": by_init,
        "by_source": by_src,
        "tickets_open": open_t,
        "tickets_closed": closed_t,
        "links_checked": l_chk,
        "links_reachable": l_ok,
        "link_reachability_pct": round(100.0 * l_ok / l_chk, 2) if l_chk > 0 else 0.0,
        "total_input_tokens": in_tok_sum,
        "total_output_tokens": out_tok_sum,
        "total_tokens": tot_tok_sum,
        "total_cost_usd": round(cost_sum, 6),
    }


def export_ledger_jsonl(output_path: str, entries: Optional[Iterable[Dict[str, Any]]] = None, db_path: Optional[str] = None) -> int:
    """Export ledger rows to newline-delimited JSON."""
    rows = list(entries) if entries is not None else query_entries(limit=10000, db_path=db_path)
    _ensure_parent_dir(output_path)
    with open(output_path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, default=str) + "\n")
    return len(rows)


def export_ledger_csv(output_path: str, entries: Optional[Iterable[Dict[str, Any]]] = None, db_path: Optional[str] = None) -> int:
    """Export ledger rows to CSV for spreadsheet / pandas analysis."""
    rows = list(entries) if entries is not None else query_entries(limit=10000, db_path=db_path)
    _ensure_parent_dir(output_path)
    fieldnames = [
        "entry_uuid", "timestamp", "initiator", "source", "model_id", "run_tag",
        "commit_sha", "user_email", "session_id", "query", "response",
        "validation_items_shown", "evaluation", "evaluation_notes",
        "user_feedback", "ticket_status", "ticket_comment",
        "response_time_sec", "success", "error_message",
        "links_checked", "links_reachable",
        "input_tokens", "output_tokens", "total_tokens", "cost_usd",
    ]
    with open(output_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for r in rows:
            out = {k: r.get(k, "") for k in fieldnames}
            out["validation_items_shown"] = json.dumps(r.get("validation_items_shown", []))
            writer.writerow(out)
    return len(rows)


def import_ledger_jsonl(input_path: str, db_path: Optional[str] = None) -> int:
    """Load/seed entries from a JSONL file into the SQLite ledger."""
    count = 0
    with open(input_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            log_query_entry(
                query=item["query"],
                response=item.get("response", ""),
                initiator=item.get("initiator", "real user"),
                source=item.get("source", "General"),
                validation_items_shown=item.get("validation_items_shown", []),
                evaluation=item.get("evaluation", "pending_review"),
                evaluation_notes=item.get("evaluation_notes", ""),
                user_feedback=item.get("user_feedback", ""),
                ticket_status=item.get("ticket_status", "none"),
                ticket_comment=item.get("ticket_comment", ""),
                response_time_sec=item.get("response_time_sec", 0.0),
                success=item.get("success", True),
                error_message=item.get("error_message", ""),
                links_checked=item.get("links_checked", 0),
                links_reachable=item.get("links_reachable", 0),
                input_tokens=item.get("input_tokens", 0),
                output_tokens=item.get("output_tokens", 0),
                total_tokens=item.get("total_tokens"),
                cost_usd=item.get("cost_usd"),
                a1_f1=item.get("a1_f1"),
                a2_score=item.get("a2_score"),
                a3_results_score=item.get("a3_results_score"),
                a3_conclusions_score=item.get("a3_conclusions_score"),
                a3_numbers_score=item.get("a3_numbers_score"),
                combined_quality_score=item.get("combined_quality_score"),
                log_check_status=item.get("log_check_status", ""),
                session_id=item.get("session_id", ""),
                user_email=item.get("user_email", ""),
                model_id=item.get("model_id", ""),
                run_tag=item.get("run_tag", ""),
                commit_sha=item.get("commit_sha", "unknown"),
                metadata=item.get("metadata", {}),
                entry_uuid=item.get("entry_uuid"),
                timestamp=item.get("timestamp"),
                db_path=db_path,
            )
            count += 1
    return count


def import_token_usage_csv(csv_path: str, db_path: Optional[str] = None) -> int:
    """Import legacy `token_usage_log.csv` rows into `query_ledger.db` (idempotent by deterministic UUID)."""
    if not os.path.exists(csv_path):
        return 0
    count = 0
    with open(csv_path, "r", encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f)
        for idx, row in enumerate(reader):
            ts = (row.get("Timestamp") or row.get("timestamp") or _utc_now_iso()).strip()
            email = (row.get("Email") or row.get("user_email") or "unknown").strip()
            sid = (row.get("Session_ID") or row.get("session_id") or "").strip()
            model = (row.get("Model") or row.get("model_id") or "").strip()
            in_tok = int(float(row.get("Input_Tokens") or row.get("input_tokens") or 0))
            out_tok = int(float(row.get("Output_Tokens") or row.get("output_tokens") or 0))
            tot_tok = int(float(row.get("Total_Tokens") or row.get("total_tokens") or (in_tok + out_tok)))
            cost = float(row.get("Cost_Est_USD") or row.get("cost_usd") or 0.0)
            q_text = (row.get("Query") or row.get("query") or f"[Legacy token_usage_log row #{idx + 1}]").strip()
            eid = str(uuid.uuid5(uuid.NAMESPACE_URL, f"token_csv:{idx}:{ts}:{sid}:{email}:{tot_tok}"))
            log_query_entry(
                entry_uuid=eid,
                timestamp=ts,
                session_id=sid,
                user_email=email,
                initiator="real user",
                source="General",
                model_id=model,
                run_tag="legacy_csv_import",
                query=q_text,
                response="Imported from legacy token_usage_log.csv",
                evaluation="pending_review",
                input_tokens=in_tok,
                output_tokens=out_tok,
                total_tokens=tot_tok,
                cost_usd=cost,
                success=True,
                db_path=db_path,
            )
            count += 1
    return count


def _cli():
    parser = argparse.ArgumentParser(description="AutoClimDS Query-Level Ledger CLI")
    parser.add_argument("--db", help="Path to SQLite ledger DB")
    parser.add_argument("--seed", nargs="?", const=DEFAULT_SAMPLE_JSONL, help="Import JSONL sample queries into ledger")
    parser.add_argument("--import-token-csv", help="Import legacy token_usage_log.csv rows into ledger")
    parser.add_argument("--list", action="store_true", help="List matching entries")
    parser.add_argument("--summary", action="store_true", help="Print JSON summary metrics")
    parser.add_argument("--initiator", choices=VALID_INITIATORS, help="Filter by initiator")
    parser.add_argument("--source", help="Filter by dataset/agent source")
    parser.add_argument("--ticket-status", choices=VALID_TICKET_STATUSES, help="Filter by ticket status")
    parser.add_argument("--run-tag", help="Filter by run_tag")
    parser.add_argument("--export-jsonl", help="Export filtered entries to JSONL")
    parser.add_argument("--export-csv", help="Export filtered entries to CSV")
    args = parser.parse_args()

    if args.seed:
        n = import_ledger_jsonl(args.seed, db_path=args.db)
        print(f"Seeded {n} ledger entries into {get_ledger_db_path(args.db)}")
    if args.import_token_csv:
        n = import_token_usage_csv(args.import_token_csv, db_path=args.db)
        print(f"Imported {n} token_usage_log CSV rows into {get_ledger_db_path(args.db)}")

    rows = query_entries(
        initiator=args.initiator,
        source=args.source,
        ticket_status=args.ticket_status,
        run_tag=args.run_tag,
        db_path=args.db,
    )

    if args.export_jsonl:
        n = export_ledger_jsonl(args.export_jsonl, entries=rows, db_path=args.db)
        print(f"Exported {n} entries to {args.export_jsonl}")
    if args.export_csv:
        n = export_ledger_csv(args.export_csv, entries=rows, db_path=args.db)
        print(f"Exported {n} entries to {args.export_csv}")

    if args.summary:
        print(json.dumps(summarize_ledger(rows, db_path=args.db), indent=2))
    elif args.list or (not args.seed and not args.export_jsonl and not args.export_csv):
        print(f"Matched {len(rows)} ledger entries:")
        for r in rows:
            print(
                f"  [{r['timestamp']}] ({r['initiator']} | {r['source']} | ticket={r['ticket_status']} | "
                f"eval={r['evaluation']} | {r['response_time_sec']}s) {r['query'][:70]}"
            )


if __name__ == "__main__":
    _cli()
