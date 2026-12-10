"""
Unified Evaluation & Benchmark Item Format (AutoClimDS <-> Ray / climate_bench v3)
=================================================================================

Single specification used across:
1. `unit_test` items (`tests/items/*.json`): AutoClimDS engineering, KG health,
   edge-case (unavailable NASA/NOAA nodes), routine, and speed unit tests.
2. `benchmark_gold` items (`tests/benchmark/gold.jsonl`): Ray's Climate QA
   benchmark v3 items structured around Task -> A1 (data) -> A2 (method) -> A3 (results/conclusions).
3. `benchmark_submission` items (`answers.jsonl`): Agent submissions formatted for `tests/benchmark/score.py`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

VALID_CATEGORIES = ("kg_health", "edge_case", "routine", "speed")
UNIT_TEST_REQUIRED_FIELDS = (
    "item_id",
    "title",
    "category",
    "source",
    "query",
    "expected",
    "validation_rules",
    "max_latency_sec",
)
# Preserved alias for backwards compatibility
REQUIRED_FIELDS = UNIT_TEST_REQUIRED_FIELDS

BENCHMARK_GOLD_REQUIRED_FIELDS = (
    "item_id",
    "source",
    "topic",
    "method_type",
    "task",
    "A1",
    "A2",
    "A3",
)
VALID_METHOD_TYPES = (
    "statistical_analysis",
    "model_training",
    "model_evaluation",
    "simulation_analysis",
    "mixed",
)
VALID_RES_TYPES = ("numeric", "direction", "ranking", "pattern", "trend")
VALID_WORKFLOW_STAGES = (
    "data_retrieval",
    "methodology",
    "computation_result",
    "synthesis_conclusion",
)


def detect_item_kind(item: Dict[str, Any]) -> str:
    """Detect whether an item is `benchmark_gold`, `benchmark_submission`, or `unit_test`."""
    if not isinstance(item, dict):
        return "unit_test"
    if "task" in item and isinstance(item.get("A1"), list) and isinstance(item.get("A2"), dict) and isinstance(item.get("A3"), dict):
        return "benchmark_gold"
    if any(k in item for k in ("A1", "A2", "A3")) and "task" not in item and "category" not in item:
        return "benchmark_submission"
    return "unit_test"


def _validate_unit_test_item(item: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    for field in UNIT_TEST_REQUIRED_FIELDS:
        if field not in item:
            errors.append(f"Missing required field: '{field}'")

    if "category" in item and item["category"] not in VALID_CATEGORIES:
        errors.append(
            f"Invalid category '{item['category']}'. Must be one of {VALID_CATEGORIES}."
        )
    if "expected" in item and not isinstance(item["expected"], dict):
        errors.append("'expected' must be a JSON object")
    if "validation_rules" in item and not isinstance(item["validation_rules"], list):
        errors.append("'validation_rules' must be a list of strings")
    if "max_latency_sec" in item:
        try:
            if float(item["max_latency_sec"]) <= 0:
                errors.append("'max_latency_sec' must be > 0")
        except (TypeError, ValueError):
            errors.append("'max_latency_sec' must be a positive number")
    return errors


def _validate_benchmark_gold_item(item: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    for field in BENCHMARK_GOLD_REQUIRED_FIELDS:
        if field not in item:
            errors.append(f"Missing required benchmark field: '{field}'")

    if "method_type" in item and item["method_type"] not in VALID_METHOD_TYPES:
        errors.append(
            f"Invalid method_type '{item['method_type']}'. Must be one of {VALID_METHOD_TYPES}."
        )
    if "workflow_stage" in item and item["workflow_stage"] not in VALID_WORKFLOW_STAGES:
        errors.append(
            f"Invalid workflow_stage '{item['workflow_stage']}'. Must be one of {VALID_WORKFLOW_STAGES}."
        )
    task = item.get("task")
    if isinstance(task, dict):
        if not isinstance(task.get("question"), str) or not task["question"].strip():
            errors.append("'task.question' must be a non-empty string")
        outs = task.get("requested_outputs")
        if outs is not None and not isinstance(outs, list):
            errors.append("'task.requested_outputs' must be a list")
    elif task is not None:
        errors.append("'task' must be a JSON object")

    a1 = item.get("A1")
    if not isinstance(a1, list) or not a1:
        errors.append("'A1' must be a non-empty list of reference datasets")
    else:
        for idx, ds in enumerate(a1):
            if not isinstance(ds, dict) or not ds.get("name"):
                errors.append(f"'A1[{idx}]' must be an object with 'name'")

    a2 = item.get("A2")
    if not isinstance(a2, dict) or not isinstance(a2.get("decisions"), list):
        errors.append("'A2' must be an object with a 'decisions' list")

    a3 = item.get("A3")
    if not isinstance(a3, dict) or not isinstance(a3.get("results"), list):
        errors.append("'A3' must be an object with a 'results' list")
    else:
        for idx, res in enumerate(a3.get("results", [])):
            if not isinstance(res, dict) or "key" not in res or res.get("type") not in VALID_RES_TYPES:
                errors.append(f"'A3.results[{idx}]' missing valid 'key' or 'type'")
    return errors


def _validate_benchmark_submission_item(item: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    if not item.get("item_id"):
        errors.append("Missing required field: 'item_id'")
    if "A1" not in item or not isinstance(item.get("A1"), list):
        errors.append("'A1' must be a list of submitted datasets")
    if "A2" not in item or not isinstance(item.get("A2"), dict):
        errors.append("'A2' must be an object with 'summary'/'steps'")
    if "A3" not in item or not isinstance(item.get("A3"), dict):
        errors.append("'A3' must be an object with 'report'/'results'/'conclusions'")
    return errors


def validate_shared_item(
    item: Dict[str, Any],
    expected_kind: Optional[str] = None,
) -> Tuple[bool, List[str]]:
    """
    Validate one item dict against the unified AutoClimDS <-> Ray specification.
    `expected_kind`: optionally enforce 'unit_test', 'benchmark_gold', or 'benchmark_submission'.
    """
    if not isinstance(item, dict):
        return False, ["Item must be a JSON object"]

    kind = expected_kind or detect_item_kind(item)
    if kind == "benchmark_gold":
        errs = _validate_benchmark_gold_item(item)
    elif kind == "benchmark_submission":
        errs = _validate_benchmark_submission_item(item)
    else:
        errs = _validate_unit_test_item(item)
    return len(errs) == 0, errs


def load_shared_items(
    path_or_dir: str | Path,
    expected_kind: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Load and validate shared-format items from `.json`/`.jsonl` file(s) or a directory."""
    p = Path(path_or_dir)
    if p.is_dir():
        files = sorted(list(p.glob("*.json")) + list(p.glob("*.jsonl")))
    elif p.is_file():
        files = [p]
    else:
        raise FileNotFoundError(f"Shared item path not found: {p}")

    items: List[Dict[str, Any]] = []
    for fp in files:
        if fp.suffix.lower() == ".jsonl":
            batch = [
                json.loads(line)
                for line in fp.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
        else:
            payload = json.loads(fp.read_text(encoding="utf-8"))
            batch = payload.get("items", []) if isinstance(payload, dict) else payload
        if not isinstance(batch, list):
            raise ValueError(f"Invalid item container in {fp}: expected list or {{'items': [...]}}")
        for idx, entry in enumerate(batch):
            ok, errs = validate_shared_item(entry, expected_kind=expected_kind)
            if not ok:
                raise ValueError(f"Schema error in {fp} item[{idx}]: {'; '.join(errs)}")
            items.append(entry)
    return items


def select_items_for_paths(
    items: Iterable[Dict[str, Any]],
    changed_files: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    Filter shared items based on changed repository paths.
    Always retains at least the 'smoke' tagged items if no explicit path matches.
    """
    items_list = list(items)
    if not changed_files:
        return items_list

    norm_changed = [c.replace("\\", "/").lower() for c in changed_files]
    selected: List[Dict[str, Any]] = []
    for item in items_list:
        affected = [a.replace("\\", "/").lower() for a in item.get("affected_paths", [])]
        if any(any(aff in ch or ch in aff for aff in affected) for ch in norm_changed):
            selected.append(item)

    if not selected:
        selected = [it for it in items_list if "smoke" in (it.get("tags") or [])]
    return selected or items_list[:3]
