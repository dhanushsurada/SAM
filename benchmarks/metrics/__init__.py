"""Metrics modules for inference cost, staged latency, reliability, compatibility, and stats."""

from benchmarks.metrics.cost import (
    CostBreakdown,
    LocalHardwarePowerProfile,
    MODEL_PRICING_PER_1M,
    compute_api_cost_usd,
    compute_local_inference_cost,
    summarize_costs,
)
from benchmarks.metrics.latency import (
    StageLatencies,
    percentile,
    summarize_latencies,
    summarize_stage,
    validate_stage_integrity,
)
from benchmarks.metrics.reliability import (
    VerificationOutcome,
    evaluate_task_outcome,
    summarize_reliability,
)
from benchmarks.metrics.compatibility import (
    CompatibilityCheckResult,
    run_compatibility_matrix,
)
from benchmarks.metrics.statistics import (
    capture_environment_metadata,
    compare_runs,
)

__all__ = [
    "CostBreakdown",
    "LocalHardwarePowerProfile",
    "MODEL_PRICING_PER_1M",
    "compute_api_cost_usd",
    "compute_local_inference_cost",
    "summarize_costs",
    "StageLatencies",
    "percentile",
    "summarize_latencies",
    "summarize_stage",
    "validate_stage_integrity",
    "VerificationOutcome",
    "evaluate_task_outcome",
    "summarize_reliability",
    "CompatibilityCheckResult",
    "run_compatibility_matrix",
    "capture_environment_metadata",
    "compare_runs",
]
