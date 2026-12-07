"""
Shared Evaluation Item Format (AutoClimDS <-> Ray)
=================================================

Defines the canonical JSON item schema shared across unit tests, the commit-aware
Evaluation Agent, and external collaborators (Ray).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

VALID_CATEGORIES = ("kg_health", "edge_case", "routine", "speed")
REQUIRED_FIELDS = (
    "item_id",
    "title",
    "category",
    "source",
    "query",
    "expected",
    "validation_rules",
    "max_latency_sec",
)


def validate_shared_item(item: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate one test item dict against the shared item schema."""
    errors: List[str] = []
    if not isinstance(item, dict):
        return False, ["Item must be a JSON object"]

    for field in REQUIRED_FIELDS:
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

    return len(errors) == 0, errors


def load_shared_items(path_or_dir: str | Path) -> List[Dict[str, Any]]:
    """Load and validate shared-format test items from a JSON file or directory."""
    p = Path(path_or_dir)
    files: List[Path]
    if p.is_dir():
        files = sorted(p.glob("*.json"))
    elif p.is_file():
        files = [p]
    else:
        raise FileNotFoundError(f"Shared item path not found: {p}")

    items: List[Dict[str, Any]] = []
    for fp in files:
        with open(fp, "r", encoding="utf-8") as f:
            payload = json.load(f)
        batch = payload.get("items", []) if isinstance(payload, dict) else payload
        if not isinstance(batch, list):
            raise ValueError(f"Invalid item container in {fp}: expected list or {{'items': [...]}}")
        for idx, entry in enumerate(batch):
            ok, errs = validate_shared_item(entry)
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
