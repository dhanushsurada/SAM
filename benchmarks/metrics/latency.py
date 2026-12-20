"""
Dimension 2: Latency and Stage Performance Metrics

Tracks every stage independently so routing latency is NEVER misrepresented
as total end-to-end agent completion speed:
- Time to first token (TTFT)
- Model inference latency
- Routing latency
- Tool execution latency
- Cross-device communication latency
- Total task completion time
- Median (p50) and p95 latency per stage
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, Iterable, List, Optional


STAGE_KEYS = (
    "ttft_ms",
    "model_inference_ms",
    "routing_ms",
    "tool_execution_ms",
    "cross_device_comm_ms",
    "total_ms",
)


@dataclass
class StageLatencies:
    ttft_ms: Optional[float] = None
    model_inference_ms: float = 0.0
    routing_ms: float = 0.0
    tool_execution_ms: float = 0.0
    cross_device_comm_ms: float = 0.0
    total_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def percentile(values: List[float], pct: float) -> Optional[float]:
    """Compute percentile via linear interpolation on sorted values."""
    clean = sorted(float(v) for v in values if v is not None)
    if not clean:
        return None
    if len(clean) == 1:
        return round(clean[0], 3)
    rank = (max(0.0, min(100.0, pct)) / 100.0) * (len(clean) - 1)
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    if lo == hi:
        return round(clean[lo], 3)
    frac = rank - lo
    return round(clean[lo] + (clean[hi] - clean[lo]) * frac, 3)


def summarize_stage(values: List[float]) -> Dict[str, Any]:
    clean = [float(v) for v in values if v is not None]
    if not clean:
        return {
            "count": 0,
            "min_ms": None,
            "median_ms": None,
            "mean_ms": None,
            "p95_ms": None,
            "max_ms": None,
        }
    return {
        "count": len(clean),
        "min_ms": round(min(clean), 3),
        "median_ms": percentile(clean, 50.0),
        "mean_ms": round(sum(clean) / len(clean), 3),
        "p95_ms": percentile(clean, 95.0),
        "max_ms": round(max(clean), 3),
    }


def summarize_latencies(records: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    items = list(records)
    summary: Dict[str, Any] = {}
    for stage in STAGE_KEYS:
        stage_vals = []
        for rec in items:
            lat = rec.get("latencies") or {}
            val = lat.get(stage)
            if val is not None:
                stage_vals.append(float(val))
        summary[stage] = summarize_stage(stage_vals)
    summary["integrity_warnings"] = validate_stage_integrity(summary)
    return summary


def validate_stage_integrity(stage_summary: Dict[str, Any]) -> List[str]:
    """
    Guardrail ensuring end-to-end total latency is measured alongside routing latency.
    Prevents claiming overall agent speed improvements from router-only measurements.
    """
    warnings: List[str] = []
    routing = stage_summary.get("routing_ms") or {}
    total = stage_summary.get("total_ms") or {}
    model = stage_summary.get("model_inference_ms") or {}

    if (routing.get("count") or 0) > 0 and (total.get("count") or 0) == 0:
        warnings.append("INVALID_SPEED_CLAIM: routing_ms recorded without total_ms end-to-end completion time.")
    r_med = routing.get("median_ms")
    t_med = total.get("median_ms")
    if r_med is not None and t_med is not None and t_med < r_med:
        warnings.append(
            f"STAGE_CONSISTENCY_ERROR: median total_ms ({t_med}) < median routing_ms ({r_med})."
        )
    if (model.get("count") or 0) == 0 and (total.get("count") or 0) > 0:
        warnings.append(
            "NOTE: model_inference_ms not populated on any tasks (deterministic Tier-1 or non-LLM run)."
        )
    return warnings
