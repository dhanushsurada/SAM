"""Offline test suite verifying the formal SAM benchmarking framework."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from benchmarks.adapters.base import validate_fair_comparison
from benchmarks.adapters.framework_adapters import build_adapter
from benchmarks.benchmark_runner import generate_markdown_report, run_adapter_suite, run_benchmark_cli
from benchmarks.datasets import load_benchmark_tasks
from benchmarks.metrics.compatibility import run_compatibility_matrix
from benchmarks.metrics.cost import (
    LocalHardwarePowerProfile,
    compute_api_cost_usd,
    compute_local_inference_cost,
    summarize_costs,
)
from benchmarks.metrics.latency import StageLatencies, percentile, summarize_latencies
from benchmarks.metrics.reliability import REQUIRED_CATEGORIES, evaluate_task_outcome
from benchmarks.metrics.statistics import compare_runs
from core.instrumentation import PerformanceProfiler


def test_dataset_completeness_and_all_required_categories():
    tasks = load_benchmark_tasks()
    assert len(tasks) >= 100, f"Expected >= 100 tasks, got {len(tasks)}"
    present_categories = {t["category"] for t in tasks}
    for cat in REQUIRED_CATEGORIES:
        assert cat in present_categories, f"Missing required benchmark category: {cat}"


def test_cost_metrics_cloud_and_local_and_zero_success_guard():
    api_usd = compute_api_cost_usd("gpt-4o-mini", input_tokens=2000, output_tokens=500)
    # 2000 * 0.15/1e6 + 500 * 0.60/1e6 = 0.0003 + 0.0003 = 0.0006
    assert abs(api_usd - 0.0006) < 1e-9

    profile = LocalHardwarePowerProfile(
        watts_under_load=40.0,
        watts_idle=10.0,
        electricity_usd_per_kwh=0.20,
        hardware_purchase_usd=1800.0,
        useful_lifespan_hours=10000.0,
    )
    local_cost = compute_local_inference_cost(
        model="qwen3.8:27b",
        inference_ms=3600.0,  # 0.001 hr
        input_tokens=500,
        output_tokens=200,
        power_profile=profile,
    )
    assert local_cost.api_cost_usd == 0.0
    assert local_cost.local_energy_cost_usd > 0.0
    assert local_cost.local_hardware_amortization_usd > 0.0
    assert local_cost.total_cost_usd > 0.0

    # Zero successful tasks must yield None rather than ZeroDivisionError
    zero_summary = summarize_costs([{"passed": False, "cost": local_cost.to_dict()}])
    assert zero_summary["cost_per_successful_task_usd"] is None


def test_latency_percentiles_and_router_only_guardrail():
    vals = [10.0, 20.0, 30.0, 40.0, 100.0]
    assert percentile(vals, 50.0) == 30.0
    p95 = percentile(vals, 95.0)
    assert p95 is not None and p95 > 80.0

    # Guardrail catches routing_ms reported without total_ms
    bad_summary = summarize_latencies(
        [{"latencies": {"routing_ms": 2.0, "total_ms": None}}]
    )
    assert any("INVALID_SPEED_CLAIM" in w for w in bad_summary["integrity_warnings"])


def test_deterministic_evaluators_never_trust_self_report():
    # Python coding task verified via real subprocess test execution
    code_task = {
        "id": "t_code",
        "category": "coding",
        "expected": {
            "type": "python_code_tests",
            "test_code": "assert add_two(2, 3) == 5\nassert add_two(-1, 1) == 0",
        },
    }
    good = evaluate_task_outcome(code_task, {"status": "ok", "output_text": "```python\ndef add_two(a, b):\n    return a + b\n```"})
    bad = evaluate_task_outcome(code_task, {"status": "ok", "output_text": "I completed add_two! ```python\ndef add_two(a, b):\n    return a - b\n```"})
    assert good.passed is True
    assert bad.passed is False and bad.failure_type == "test_failure"

    # Recovery deduplication check
    rec_task = {
        "id": "t_rec",
        "category": "recovery",
        "expected": {"type": "recovery_no_duplicate", "final_status": "completed", "execution_count": 1, "single_task_id": True},
    }
    dup_fail = evaluate_task_outcome(
        rec_task,
        {
            "status": "ok",
            "output_text": "{}",
            "structured_output": {"final_status": "completed", "execution_count": 2, "deduplicated_same_task_id": False},
        },
    )
    assert dup_fail.passed is False
    assert dup_fail.failure_type == "duplicate_execution"


def test_fairness_and_baseline_regression_comparison():
    run_a = {
        "metadata": {"adapter": "SAM", "execution_mode": "local-stack", "dataset_sha256_prefix": "abc", "os": "Darwin", "hardware": {"cpu": "M3"}},
        "reliability": {"success_rate": 1.0},
        "latency": {"total_ms": {"count": 10, "median_ms": 50.0, "p95_ms": 100.0}, "routing_ms": {"count": 10, "median_ms": 1.0}},
        "cost": {"cost_per_successful_task_usd": 0.001},
    }
    run_b = {
        "metadata": {"adapter": "OpenAI-Agent", "execution_mode": "live", "dataset_sha256_prefix": "abc", "os": "Darwin", "hardware": {"cpu": "M3"}},
        "reliability": {"success_rate": 0.85},
        "latency": {"total_ms": {"count": 10, "median_ms": 800.0, "p95_ms": 1500.0}},
        "cost": {"cost_per_successful_task_usd": 0.003},
    }
    fairness = validate_fair_comparison(run_a, run_b)
    assert any("EXECUTION_MODE_MISMATCH" in w for w in fairness)

    comp = compare_runs(run_b, run_a)
    assert comp["passed_regression_gate"] is False
    assert len(comp["regressions"]) >= 2


def test_core_instrumentation_profiler_extensions():
    prof = PerformanceProfiler()
    turn = prof.start_turn("t1", "hello")
    turn.record_tool_routing(1.2)
    turn.record_model_inference(25.0)
    turn.record_usage(input_tokens=100, output_tokens=40, estimated_cost_usd=0.0002, provider="openai", model="gpt-4o-mini")
    turn.finish(success=True)
    summary = prof.get_summary()
    assert summary["total_input_tokens"] == 100
    assert summary["total_output_tokens"] == 40
    assert summary["p50_total_latency_ms"] >= 0.0
    assert summary["p95_total_latency_ms"] >= summary["p50_total_latency_ms"]


def test_end_to_end_local_stack_runner_and_compatibility():
    sam = build_adapter("sam", execution_mode="local-stack")
    # Pick one deterministic task from each deterministic suite
    tasks = load_benchmark_tasks(categories=["desktop_automation", "browser_automation", "system_operations", "memory", "cross_device", "recovery"])
    run = run_adapter_suite(sam, tasks=tasks, repetitions=1, include_compatibility=True, root_dir=ROOT)
    assert run["reliability"]["total_tasks"] == len(tasks)
    assert run["reliability"]["success_rate"] == 1.0, json.dumps(run["raw_results"], indent=2)
    assert run["compatibility"] is not None
    assert run["compatibility"]["summary_counts"].get("verified", 0) >= 2

    with tempfile.TemporaryDirectory() as tmp:
        report_file = Path(tmp) / "REPORT.md"
        rc = run_benchmark_cli(
            [
                "--adapters", "sam", "openai", "langgraph",
                "--mode", "local-stack",
                "--categories", "desktop_automation", "memory", "recovery",
                "--limit", "15",
                "--no-save",
                "--skip-compatibility",
                "--report-out", str(report_file),
            ]
        )
        assert rc == 0
        text = report_file.read_text(encoding="utf-8")
        assert "SAM Formal System Benchmark Report" in text
        assert "OpenAI-Agent" in text
        assert "LangGraph" in text
