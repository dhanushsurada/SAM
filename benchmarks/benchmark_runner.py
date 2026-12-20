#!/usr/bin/env python3
"""
Formal SAM Continuous Benchmarking Runner

Evaluates SAM (and optional comparable agent platforms: OpenAI, LangGraph,
AutoGen, CrewAI) across four dimensions:
1. Inference Cost (tokens, cloud USD cost, local energy & hardware utilization)
2. Latency & Performance (TTFT, model inference, routing, tool exec, cross-device, total + p50/p95)
3. Task Success Rate (fixed 105-task suite verified strictly via ground-truth assertions)
4. Compatibility (OS, Android tiers, providers, model families, offline/online, network recovery)

Usage:
  python benchmarks/benchmark_runner.py --adapters sam --mode live --model SparkLLM/Spark-X2.6-4B:latest
  python benchmarks/benchmark_runner.py --adapters sam openai langgraph autogen crewai --mode local-stack
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from benchmarks.adapters.base import AgentAdapter, validate_fair_comparison  # noqa: E402
from benchmarks.adapters.framework_adapters import build_adapter  # noqa: E402
from benchmarks.datasets import DATASET_VERSION, DATASETS_DIR, load_benchmark_tasks  # noqa: E402
from benchmarks.metrics.compatibility import run_compatibility_matrix  # noqa: E402
from benchmarks.metrics.cost import summarize_costs  # noqa: E402
from benchmarks.metrics.latency import summarize_latencies  # noqa: E402
from benchmarks.metrics.reliability import evaluate_task_outcome, summarize_reliability  # noqa: E402
from benchmarks.metrics.statistics import capture_environment_metadata, compare_runs  # noqa: E402


RESULTS_DIR = ROOT_DIR / "benchmarks" / "results"
REPORTS_DIR = ROOT_DIR / "benchmarks" / "reports"
DEFAULT_REPORT_PATH = REPORTS_DIR / "SAM_BENCHMARK_REPORT.md"


def run_adapter_suite(
    adapter: AgentAdapter,
    tasks: Sequence[Dict[str, Any]],
    repetitions: int = 1,
    ollama_host: str = "http://localhost:11434",
    include_compatibility: bool = True,
    root_dir: Path = ROOT_DIR,
) -> Dict[str, Any]:
    """Execute benchmark tasks on one adapter and return full structured measurement record."""
    hc = adapter.healthcheck()
    model_name = str(hc.get("model") or getattr(adapter, "model", "unknown"))
    metadata = capture_environment_metadata(
        root_dir=root_dir,
        model_name=model_name,
        model_version=model_name,
        dataset_version=DATASET_VERSION,
        dataset_dir=DATASETS_DIR,
        repetitions=repetitions,
        adapter_name=adapter.name,
        execution_mode=getattr(adapter, "execution_mode", "live"),
    )
    metadata["healthcheck"] = hc

    raw_records: List[Dict[str, Any]] = []
    for rep in range(1, max(1, repetitions) + 1):
        for task in tasks:
            raw_out = adapter.run_task(task)
            verification = evaluate_task_outcome(task, raw_out)
            raw_records.append(
                {
                    "task_id": task["id"],
                    "category": task["category"],
                    "repetition": rep,
                    "status": raw_out.get("status"),
                    "passed": verification.passed,
                    "latencies": raw_out.get("latencies") or {},
                    "cost": raw_out.get("cost") or {},
                    "verification": verification.to_dict(),
                    "error": raw_out.get("error"),
                }
            )

    unexecuted_statuses = {"skipped", "not_configured", "dependency_missing"}
    evaluated_records = [r for r in raw_records if r.get("status") not in unexecuted_statuses]
    unexecuted_records = [r for r in raw_records if r.get("status") in unexecuted_statuses]
    skipped_records = [r for r in raw_records if r.get("status") == "skipped"]
    unexecuted_breakdown: Dict[str, int] = {}
    for rec in unexecuted_records:
        st = str(rec.get("status") or "unknown")
        unexecuted_breakdown[st] = unexecuted_breakdown.get(st, 0) + 1

    # Summarize reliability, latency, and cost strictly over executed records so
    # unconfigured or missing-SDK adapters report N/A instead of misleading 0ms / 0%.
    reliability = summarize_reliability(evaluated_records)
    reliability["skipped_tasks"] = len(skipped_records)
    reliability["unexecuted_tasks"] = len(unexecuted_records)
    reliability["unexecuted_breakdown"] = unexecuted_breakdown
    reliability["scheduled_total_tasks"] = len(raw_records)

    latency = summarize_latencies(evaluated_records)
    cost = summarize_costs(evaluated_records)

    compatibility = (
        run_compatibility_matrix(root_dir=root_dir, ollama_host=ollama_host)
        if include_compatibility
        else None
    )

    return {
        "metadata": metadata,
        "reliability": reliability,
        "latency": latency,
        "cost": cost,
        "compatibility": compatibility,
        "raw_results": raw_records,
    }


def save_run_result(run_payload: Dict[str, Any], results_dir: Path = RESULTS_DIR) -> Path:
    results_dir.mkdir(parents=True, exist_ok=True)
    meta = run_payload.get("metadata") or {}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    commit = str(meta.get("git_commit") or "unknown").replace("/", "_")
    adapter_slug = str(meta.get("adapter") or "agent").lower().replace(" ", "_")
    out_path = results_dir / f"{stamp}_{commit}_{adapter_slug}.json"
    out_path.write_text(json.dumps(run_payload, indent=2), encoding="utf-8")
    return out_path


def find_previous_baseline(adapter_name: str, exclude_path: Optional[Path] = None, results_dir: Path = RESULTS_DIR) -> Optional[Path]:
    slug = adapter_name.lower().replace(" ", "_")
    candidates = sorted(results_dir.glob(f"*_{slug}.json"), reverse=True)
    for c in candidates:
        if exclude_path and c.resolve() == exclude_path.resolve():
            continue
        return c
    return None


def _fmt_ms(val: Optional[float]) -> str:
    return f"{val:.2f} ms" if val is not None else "N/A"


def _fmt_usd(val: Optional[float]) -> str:
    if val is None:
        return "N/A"
    return f"${val:.6f}"


def generate_markdown_report(
    runs: Sequence[Dict[str, Any]],
    comparisons: Sequence[Dict[str, Any]] = (),
    fairness_notes: Sequence[str] = (),
) -> str:
    """Render an empirical benchmark report strictly from actual run measurements."""
    lines: List[str] = []
    lines.append("# SAM Formal System Benchmark Report")
    lines.append("")
    if not runs:
        lines.append("No benchmark runs recorded yet.")
        return "\n".join(lines) + "\n"

    primary_meta = runs[0].get("metadata") or {}
    hw = primary_meta.get("hardware") or {}
    lines.append("## Run Environment & Provenance")
    lines.append("")
    lines.append(f"- **Timestamp (UTC):** `{primary_meta.get('timestamp_utc', 'unknown')}`")
    lines.append(f"- **SAM Git Commit:** `{primary_meta.get('git_commit', 'unknown')}` (branch `{primary_meta.get('git_branch', 'unknown')}`, dirty={primary_meta.get('git_dirty')})")
    lines.append(f"- **OS & Architecture:** `{primary_meta.get('os')} {primary_meta.get('os_version')} ({primary_meta.get('architecture')})` · Python `{primary_meta.get('python_version')}`")
    lines.append(f"- **Hardware:** `{hw.get('cpu', 'unknown')}` · {hw.get('logical_cores')} logical cores · {hw.get('ram_gb')} GB RAM")
    lines.append(f"- **Dataset Version:** `{primary_meta.get('dataset_version')}` (`sha256:{primary_meta.get('dataset_sha256_prefix')}`)")
    lines.append(f"- **Repetitions per task:** `{primary_meta.get('repetitions')}`")
    lines.append("")

    # Section 1: Cross-System Executive Table
    lines.append("## 1. Competitor & System Overview")
    lines.append("")
    lines.append("| System | Mode | Model | Health / Availability | Executed / Scheduled | Pass Rate | Median Total Latency | p95 Total Latency | Cost / Successful Task |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for run in runs:
        m = run.get("metadata") or {}
        rel = run.get("reliability") or {}
        lat = (run.get("latency") or {}).get("total_ms") or {}
        cost = run.get("cost") or {}
        hc = m.get("healthcheck") or {}
        status_lbl = hc.get("status", "unknown")
        executed = rel.get("total_tasks", 0)
        sched = rel.get("scheduled_total_tasks", executed)
        pass_pct = f"{(rel.get('success_rate', 0.0) * 100.0):.1f}%" if executed > 0 else "N/A"
        lines.append(
            f"| {m.get('adapter')} | `{m.get('execution_mode')}` | `{m.get('model')}` | `{status_lbl}` | "
            f"{executed}/{sched} | {pass_pct} | {_fmt_ms(lat.get('median_ms'))} | {_fmt_ms(lat.get('p95_ms'))} | "
            f"{_fmt_usd(cost.get('cost_per_successful_task_usd'))} |"
        )
    lines.append("")

    if fairness_notes:
        lines.append("### Comparison Fairness & Guardrail Notes")
        for note in fairness_notes:
            lines.append(f"- `{note}`")
        lines.append("")

    # Per-adapter deep breakdown
    for run in runs:
        m = run.get("metadata") or {}
        rel = run.get("reliability") or {}
        lat = run.get("latency") or {}
        cost = run.get("cost") or {}

        lines.append(f"## 2. Detailed Measurements — {m.get('adapter')} (`{m.get('model')}`)")
        lines.append("")

        # Dimension 1: Inference Cost
        lines.append("### Dimension 1: Inference Cost & Token Usage")
        lines.append("")
        lines.append("| Metric | Measured Value |")
        lines.append("| --- | --- |")
        lines.append(f"| Input tokens (total / avg) | {cost.get('total_input_tokens', 0)} / {cost.get('avg_input_tokens', 0.0)} |")
        lines.append(f"| Output tokens (total / avg) | {cost.get('total_output_tokens', 0)} / {cost.get('avg_output_tokens', 0.0)} |")
        lines.append(f"| Cloud API cost (total) | {_fmt_usd(cost.get('total_api_cost_usd'))} |")
        lines.append(f"| Local energy + hardware utilization cost | {_fmt_usd((cost.get('total_local_energy_cost_usd') or 0.0) + (cost.get('total_local_hardware_cost_usd') or 0.0))} |")
        lines.append(f"| Total inference cost | {_fmt_usd(cost.get('total_cost_usd'))} |")
        lines.append(f"| Cost per task | {_fmt_usd(cost.get('cost_per_task_usd'))} |")
        lines.append(f"| Cost per successful task | {_fmt_usd(cost.get('cost_per_successful_task_usd'))} |")
        lines.append("")

        # Dimension 2: Stage-by-Stage Latency
        lines.append("### Dimension 2: Latency Breakdown (Every Stage Measured Independently)")
        lines.append("")
        lines.append("| Stage | Samples | Min | Median (p50) | Mean | p95 | Max |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        stage_labels = (
            ("ttft_ms", "Time to First Token (TTFT)"),
            ("model_inference_ms", "Model Inference Latency"),
            ("routing_ms", "Routing Latency"),
            ("tool_execution_ms", "Tool / Memory Execution"),
            ("cross_device_comm_ms", "Cross-Device Communication"),
            ("total_ms", "**Total End-to-End Task Time**"),
        )
        for key, label in stage_labels:
            st = lat.get(key) or {}
            lines.append(
                f"| {label} | {st.get('count', 0)} | {_fmt_ms(st.get('min_ms'))} | "
                f"{_fmt_ms(st.get('median_ms'))} | {_fmt_ms(st.get('mean_ms'))} | "
                f"{_fmt_ms(st.get('p95_ms'))} | {_fmt_ms(st.get('max_ms'))} |"
            )
        lines.append("")
        for warn in lat.get("integrity_warnings") or []:
            lines.append(f"- Latency note: `{warn}`")
        if lat.get("integrity_warnings"):
            lines.append("")

        # Dimension 3: Task Success Rate by Category
        lines.append("### Dimension 3: Task Success Rate by Category (Ground-Truth Evaluated)")
        lines.append("")
        lines.append("| Category | Total | Passed | Failed | Success Rate |")
        lines.append("| --- | --- | --- | --- | --- |")
        for cat, stats in (rel.get("by_category") or {}).items():
            lines.append(
                f"| `{cat}` | {stats['total']} | {stats['passed']} | {stats['failed']} | "
                f"{stats['success_rate'] * 100.0:.1f}% |"
            )
        lines.append("")
        if rel.get("unexecuted_tasks"):
            lines.append(
                f"- Unexecuted tasks in this environment/mode: `{rel['unexecuted_tasks']}` "
                f"(`{json.dumps(rel.get('unexecuted_breakdown') or {})}`, not counted as failures or passes)."
            )
            lines.append("")
        if rel.get("failure_taxonomy"):
            lines.append(f"- Failure breakdown: `{json.dumps(rel['failure_taxonomy'])}`")
            lines.append("")

        # Dimension 4: Compatibility Matrix (emit once per SAM / host run)
        compat = run.get("compatibility")
        if compat:
            lines.append("## 3. Compatibility Matrix (OS, Android, Providers, Models, Resilience)")
            lines.append("")
            lines.append("| Dimension | Target | Status | Observed Detail |")
            lines.append("| --- | --- | --- | --- |")
            for item in compat.get("checks") or []:
                lines.append(
                    f"| `{item['dimension']}` | `{item['target']}` | **{item['status']}** | {item['detail']} |"
                )
            lines.append("")

    if comparisons:
        lines.append("## 4. Continuous Baseline Comparison")
        lines.append("")
        for comp in comparisons:
            lines.append(
                f"- Baseline `{comp.get('baseline_commit')}` ({comp.get('baseline_timestamp')}): "
                f"success_delta=`{comp.get('success_rate_delta')}`, "
                f"median_ms_delta=`{comp.get('median_total_latency_ms_delta')}`, "
                f"p95_ms_delta=`{comp.get('p95_total_latency_ms_delta')}`, "
                f"regression_gate=`{comp.get('passed_regression_gate')}`"
            )
            for reg in comp.get("regressions") or []:
                lines.append(f"  - REGRESSION: {reg}")
        lines.append("")

    return "\n".join(lines)


def run_benchmark_cli(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Formal SAM Benchmarking Runner")
    parser.add_argument(
        "--adapters",
        nargs="+",
        default=["sam"],
        help="Adapters to run: sam openai langgraph autogen crewai",
    )
    parser.add_argument(
        "--mode",
        choices=("live", "local-stack"),
        default="live",
        help="`live` runs real Ollama/cloud inference; `local-stack` tests deterministic SAM subsystems offline.",
    )
    parser.add_argument("--model", default="SparkLLM/Spark-X2.6-4B:latest", help="Primary SAM / local model tag")
    parser.add_argument("--openai-model", default="gpt-4o-mini", help="OpenAI comparison model")
    parser.add_argument("--ollama-host", default="http://localhost:11434", help="Local Ollama host URL")
    parser.add_argument("--categories", nargs="*", default=None, help="Filter specific task categories")
    parser.add_argument("--limit", type=int, default=None, help="Optional cap on task count")
    parser.add_argument("--repetitions", type=int, default=1, help="Number of repetitions per task")
    parser.add_argument("--baseline", type=Path, default=None, help="Explicit baseline JSON file to compare against")
    parser.add_argument("--auto-baseline", action="store_true", help="Compare SAM against latest prior saved SAM run")
    parser.add_argument("--skip-compatibility", action="store_true", help="Skip compatibility matrix probing")
    parser.add_argument("--report-out", type=Path, default=DEFAULT_REPORT_PATH, help="Markdown report destination")
    parser.add_argument("--no-save", action="store_true", help="Do not write JSON artifacts to benchmarks/results")
    parser.add_argument("--fail-on-regression", action="store_true", help="Return exit code 1 if baseline regression detected")
    args = parser.parse_args(argv)

    tasks = load_benchmark_tasks(categories=args.categories, limit=args.limit)
    runs: List[Dict[str, Any]] = []
    saved_paths: List[Path] = []
    comparisons: List[Dict[str, Any]] = []
    fairness_notes: List[str] = []

    for idx, adapter_name in enumerate(args.adapters):
        kwargs: Dict[str, Any] = {"execution_mode": args.mode}
        key = adapter_name.strip().lower()
        if key == "sam":
            kwargs["model"] = args.model
            kwargs["ollama_host"] = args.ollama_host
        elif key in ("openai", "openai-agent"):
            kwargs["model"] = args.openai_model

        adapter = build_adapter(adapter_name, **kwargs)
        run_payload = run_adapter_suite(
            adapter=adapter,
            tasks=tasks,
            repetitions=args.repetitions,
            ollama_host=args.ollama_host,
            include_compatibility=(idx == 0 and not args.skip_compatibility),
        )
        runs.append(run_payload)
        if not args.no_save:
            saved_paths.append(save_run_result(run_payload))

    # Fairness checks across multi-adapter runs
    if len(runs) > 1:
        anchor = runs[0]
        for peer in runs[1:]:
            fairness_notes.extend(validate_fair_comparison(anchor, peer))

    # Baseline comparison for SAM (first run)
    if runs:
        sam_run = runs[0]
        sam_saved = saved_paths[0] if saved_paths else None
        base_path = args.baseline
        if base_path is None and args.auto_baseline:
            base_path = find_previous_baseline(sam_run["metadata"]["adapter"], exclude_path=sam_saved)
        if base_path and base_path.exists():
            base_payload = json.loads(base_path.read_text(encoding="utf-8"))
            fairness_notes.extend(validate_fair_comparison(base_payload, sam_run))
            comparisons.append(compare_runs(sam_run, base_payload))

    if args.report_out:
        args.report_out.parent.mkdir(parents=True, exist_ok=True)
        args.report_out.write_text(
            generate_markdown_report(runs=runs, comparisons=comparisons, fairness_notes=fairness_notes),
            encoding="utf-8",
        )

    for run in runs:
        m = run["metadata"]
        rel = run["reliability"]
        tot = (run["latency"] or {}).get("total_ms") or {}
        pass_str = f"{rel['success_rate']*100:.1f}%" if rel["total_tasks"] > 0 else "N/A"
        print(
            f"[BENCH] {m['adapter']} ({m['execution_mode']}, model={m['model']}): "
            f"{rel['passed_tasks']}/{rel['total_tasks']} passed ({pass_str}), "
            f"unexecuted={rel.get('unexecuted_tasks', 0)}, "
            f"median={_fmt_ms(tot.get('median_ms'))}, p95={_fmt_ms(tot.get('p95_ms'))}"
        )
    if saved_paths:
        print(f"[BENCH] Saved JSON results: {', '.join(str(p) for p in saved_paths)}")
    if args.report_out:
        print(f"[BENCH] Report written: {args.report_out}")

    if args.fail_on_regression and any(not c.get("passed_regression_gate", True) for c in comparisons):
        print("[BENCH] Regression gate FAILED against baseline.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run_benchmark_cli())
