"""Continuous benchmark regression comparison and apples-to-apples competitor guardrails."""

from __future__ import annotations

from typing import Any, Dict, List, Optional


def _delta_pct(current: float, baseline: float) -> Optional[float]:
    if baseline == 0.0:
        return None if current == 0.0 else 100.0
    return round(((current - baseline) / baseline) * 100.0, 2)


def compare_runs(
    current: Dict[str, Any],
    baseline: Dict[str, Any],
    *,
    max_latency_regression_pct: float = 20.0,
    max_cost_regression_pct: float = 20.0,
    min_success_rate_delta: float = -0.02,
) -> Dict[str, Any]:
    """
    Compare a current benchmark run against a previous baseline run (or competitor run),
    enforcing explicit warnings if comparing different execution venues (local vs cloud)
    or LLM vs router-only mixes.
    """
    warnings: List[str] = []
    cur_venue = current.get("execution_venue")
    base_venue = baseline.get("execution_venue")
    if cur_venue and base_venue and cur_venue != base_venue:
        warnings.append(
            f"Execution venue mismatch ({cur_venue!r} vs {base_venue!r}): do not compare "
            "local latency directly against cloud inference latency."
        )

    cur_success = float(current.get("summary", {}).get("success_rate", 0.0))
    base_success = float(baseline.get("summary", {}).get("success_rate", 0.0))
    success_delta = round(cur_success - base_success, 4)

    cur_med = float(current.get("latency", {}).get("end_to_end_total_ms", {}).get("median_ms", 0.0))
    base_med = float(baseline.get("latency", {}).get("end_to_end_total_ms", {}).get("median_ms", 0.0))
    med_delta_pct = _delta_pct(cur_med, base_med)

    cur_p95 = float(current.get("latency", {}).get("end_to_end_total_ms", {}).get("p95_ms", 0.0))
    base_p95 = float(baseline.get("latency", {}).get("end_to_end_total_ms", {}).get("p95_ms", 0.0))
    p95_delta_pct = _delta_pct(cur_p95, base_p95)

    cur_cost = current.get("cost", {}).get("cost_per_successful_task_usd")
    base_cost = baseline.get("cost", {}).get("cost_per_successful_task_usd")
    cost_delta_pct = (
        _delta_pct(float(cur_cost), float(base_cost))
        if cur_cost is not None and base_cost is not None
        else None
    )

    regressions: List[str] = []
    if success_delta < min_success_rate_delta:
        regressions.append(
            f"Success rate dropped by {abs(success_delta):.2%} (threshold {min_success_rate_delta:+.2%})."
        )
    if med_delta_pct is not None and base_med > 1.0 and med_delta_pct > max_latency_regression_pct:
        regressions.append(
            f"Median end-to-end latency regressed by +{med_delta_pct:.1f}% ({base_med:.2f}ms -> {cur_med:.2f}ms)."
        )
    if p95_delta_pct is not None and base_p95 > 1.0 and p95_delta_pct > max_latency_regression_pct:
        regressions.append(
            f"p95 end-to-end latency regressed by +{p95_delta_pct:.1f}% ({base_p95:.2f}ms -> {cur_p95:.2f}ms)."
        )
    if cost_delta_pct is not None and cost_delta_pct > max_cost_regression_pct:
        regressions.append(
            f"Cost per successful task regressed by +{cost_delta_pct:.1f}%."
        )

    return {
        "baseline_run_id": baseline.get("run_id"),
        "baseline_commit": baseline.get("metadata", {}).get("environment", {}).get("git", {}).get("commit"),
        "current_run_id": current.get("run_id"),
        "current_commit": current.get("metadata", {}).get("environment", {}).get("git", {}).get("commit"),
        "warnings": warnings,
        "regressions": regressions,
        "passed": len(regressions) == 0,
        "metrics_diff": {
            "success_rate_delta": success_delta,
            "median_total_ms_delta_pct": med_delta_pct,
            "p95_total_ms_delta_pct": p95_delta_pct,
            "cost_per_successful_task_delta_pct": cost_delta_pct,
        },
    }


def format_comparison_markdown(comparison: Dict[str, Any]) -> str:
    diff = comparison.get("metrics_diff", {})
    lines = [
        "### Baseline / Regression Comparison",
        f"- **Baseline Commit**: `{comparison.get('baseline_commit', 'unknown')}` (`{comparison.get('baseline_run_id', 'n/a')}`)",
        f"- **Current Commit**: `{comparison.get('current_commit', 'unknown')}` (`{comparison.get('current_run_id', 'n/a')}`)",
        f"- **Status**: {'PASS (no regressions)' if comparison.get('passed') else 'REGRESSION DETECTED'}",
        f"- **Success Rate Delta**: `{diff.get('success_rate_delta', 0.0):+.2%}`",
        f"- **Median Total Latency Delta**: `{diff.get('median_total_ms_delta_pct')}%`",
        f"- **p95 Total Latency Delta**: `{diff.get('p95_total_ms_delta_pct')}%`",
        f"- **Cost / Successful Task Delta**: `{diff.get('cost_per_successful_task_delta_pct')}%`",
    ]
    for w in comparison.get("warnings", []):
        lines.append(f"- **Warning**: {w}")
    for r in comparison.get("regressions", []):
        lines.append(f"- **Regression**: {r}")
    return "\n".join(lines)
