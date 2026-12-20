"""
Statistical Metadata Capture and Continuous Release Comparison

Captures git commit, model & version, hardware config, OS, dataset version,
repetitions, and diffs current benchmark runs against previous baselines.
"""

from __future__ import annotations

import hashlib
import os
import platform
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional


def _run_git(args: List[str], cwd: Path) -> Optional[str]:
    try:
        out = subprocess.check_output(["git", *args], cwd=str(cwd), stderr=subprocess.DEVNULL, text=True)
        return out.strip()
    except Exception:
        return None


def _detect_ram_gb() -> Optional[float]:
    try:
        if hasattr(os, "sysconf") and "SC_PHYS_PAGES" in os.sysconf_names and "SC_PAGE_SIZE" in os.sysconf_names:
            pages = os.sysconf("SC_PHYS_PAGES")
            page_size = os.sysconf("SC_PAGE_SIZE")
            if pages > 0 and page_size > 0:
                return round((pages * page_size) / (1024 ** 3), 2)
    except Exception:
        pass
    if platform.system() == "Darwin":
        try:
            raw = subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True, stderr=subprocess.DEVNULL).strip()
            return round(int(raw) / (1024 ** 3), 2)
        except Exception:
            pass
    return None


def _detect_cpu_brand() -> str:
    if platform.system() == "Darwin":
        try:
            brand = subprocess.check_output(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
            if brand:
                return brand
        except Exception:
            pass
    return platform.processor() or platform.machine()


def compute_dataset_checksum(dataset_dir: Path) -> str:
    hasher = hashlib.sha256()
    for file_path in sorted(dataset_dir.glob("*.json")):
        hasher.update(file_path.name.encode("utf-8"))
        hasher.update(file_path.read_bytes())
    return hasher.hexdigest()[:16]


def capture_environment_metadata(
    root_dir: Path,
    model_name: str,
    model_version: str,
    dataset_version: str,
    dataset_dir: Path,
    repetitions: int,
    adapter_name: str,
    execution_mode: str,
) -> Dict[str, Any]:
    commit = _run_git(["rev-parse", "--short", "HEAD"], root_dir) or "unknown"
    dirty_status = _run_git(["status", "--porcelain"], root_dir)
    is_dirty = bool(dirty_status) if dirty_status is not None else None
    branch = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], root_dir) or "unknown"

    return {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "git_commit": commit,
        "git_branch": branch,
        "git_dirty": is_dirty,
        "adapter": adapter_name,
        "execution_mode": execution_mode,
        "model": model_name,
        "model_version": model_version,
        "os": platform.system(),
        "os_version": platform.mac_ver()[0] if platform.system() == "Darwin" else platform.version(),
        "architecture": platform.machine(),
        "python_version": platform.python_version(),
        "hardware": {
            "cpu": _detect_cpu_brand(),
            "logical_cores": os.cpu_count(),
            "ram_gb": _detect_ram_gb(),
        },
        "dataset_version": dataset_version,
        "dataset_sha256_prefix": compute_dataset_checksum(dataset_dir) if dataset_dir.exists() else None,
        "repetitions": repetitions,
    }


def _safe_delta(curr: Optional[float], prev: Optional[float]) -> Optional[float]:
    if curr is None or prev is None:
        return None
    return round(curr - prev, 6)


def _safe_pct_change(curr: Optional[float], prev: Optional[float]) -> Optional[float]:
    if curr is None or prev is None or prev == 0:
        return None
    return round(((curr - prev) / prev) * 100.0, 2)


def compare_runs(current: Dict[str, Any], baseline: Dict[str, Any]) -> Dict[str, Any]:
    """Compare a current run payload against a saved baseline run payload."""
    cur_rel = current.get("reliability") or {}
    base_rel = baseline.get("reliability") or {}

    cur_lat = (current.get("latency") or {}).get("total_ms") or {}
    base_lat = (baseline.get("latency") or {}).get("total_ms") or {}

    cur_cost = current.get("cost") or {}
    base_cost = baseline.get("cost") or {}

    success_delta = _safe_delta(cur_rel.get("success_rate"), base_rel.get("success_rate"))
    median_ms_delta = _safe_delta(cur_lat.get("median_ms"), base_lat.get("median_ms"))
    p95_ms_delta = _safe_delta(cur_lat.get("p95_ms"), base_lat.get("p95_ms"))
    cost_per_success_pct = _safe_pct_change(
        cur_cost.get("cost_per_successful_task_usd"),
        base_cost.get("cost_per_successful_task_usd"),
    )

    regressions: List[str] = []
    if success_delta is not None and success_delta < -0.02:
        regressions.append(f"Success rate dropped by {abs(success_delta) * 100:.2f} percentage points")
    if p95_ms_delta is not None and (base_lat.get("p95_ms") or 0) > 0:
        p95_pct = (p95_ms_delta / base_lat["p95_ms"]) * 100.0
        if p95_pct > 20.0:
            regressions.append(f"p95 total latency regressed by +{p95_pct:.1f}%")
    if cost_per_success_pct is not None and cost_per_success_pct > 15.0:
        regressions.append(f"Cost per successful task increased by +{cost_per_success_pct:.1f}%")

    return {
        "baseline_commit": (baseline.get("metadata") or {}).get("git_commit"),
        "baseline_timestamp": (baseline.get("metadata") or {}).get("timestamp_utc"),
        "success_rate_delta": success_delta,
        "median_total_latency_ms_delta": median_ms_delta,
        "p95_total_latency_ms_delta": p95_ms_delta,
        "cost_per_successful_task_pct_change": cost_per_success_pct,
        "regressions": regressions,
        "passed_regression_gate": len(regressions) == 0,
    }
