"""Fixed benchmark dataset loader and validator (>= 100 tasks across 8 categories)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence


DATASET_VERSION = "1.0.0"
DATASETS_DIR = Path(__file__).resolve().parent
DATASET_FILES = (
    "reasoning.json",
    "coding.json",
    "automation.json",
    "memory.json",
    "cross_device.json",
)


def load_benchmark_tasks(
    categories: Optional[Sequence[str]] = None,
    limit: Optional[int] = None,
    dataset_dir: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    """Load all benchmark tasks cleanly, validating unique IDs and required fields."""
    base = dataset_dir or DATASETS_DIR
    tasks: List[Dict[str, Any]] = []
    seen_ids = set()

    for fname in DATASET_FILES:
        fpath = base / fname
        if not fpath.exists():
            raise FileNotFoundError(f"Missing benchmark dataset file: {fpath}")
        payload = json.loads(fpath.read_text(encoding="utf-8"))
        entries = payload.get("tasks") if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            raise ValueError(f"Invalid dataset format in {fname}")
        for task in entries:
            tid = task.get("id")
            if not tid or tid in seen_ids:
                raise ValueError(f"Duplicate or missing task id in {fname}: {tid!r}")
            if not task.get("category") or not task.get("prompt") or not task.get("expected"):
                raise ValueError(f"Incomplete task schema for {tid!r} in {fname}")
            seen_ids.add(tid)
            tasks.append(task)

    if categories:
        allowed = {c.strip().lower() for c in categories if c.strip()}
        tasks = [t for t in tasks if str(t["category"]).lower() in allowed]

    if limit is not None and limit > 0:
        tasks = tasks[:limit]

    return tasks
