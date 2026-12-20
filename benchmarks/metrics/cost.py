"""
Dimension 1: Inference Cost Metrics

Measures full task inference economics across both cloud APIs and local execution:
- Input & output token consumption
- Cloud API cost per task (provider pricing per 1M tokens)
- Local inference cost (electricity draw + amortized hardware utilization)
- Cost per task and Cost per successful task
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, Iterable, Optional, Tuple


# Published per-1M token USD pricing (input, output) for reference comparison.
# Override or pass custom pricing via runner configuration if rates change.
MODEL_PRICING_PER_1M: Dict[str, Tuple[float, float]] = {
    # OpenAI
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "o3-mini": (1.10, 4.40),
    "o1-mini": (1.10, 4.40),
    # Anthropic
    "claude-3-5-sonnet-20241022": (3.00, 15.00),
    "claude-3-5-haiku-20241022": (0.80, 4.00),
    # Google Gemini
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-1.5-flash": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 5.00),
    # Groq
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "mixtral-8x7b-32768": (0.24, 0.24),
    # OpenRouter
    "meta-llama/llama-3.3-70b-instruct": (0.12, 0.30),
    "deepseek/deepseek-chat": (0.27, 1.10),
}


@dataclass
class LocalHardwarePowerProfile:
    """Explicit energy + hardware amortization profile for local inference cost."""

    device_label: str = "Apple Silicon / Desktop Workstation"
    watts_under_load: float = 35.0
    watts_idle: float = 8.0
    electricity_usd_per_kwh: float = 0.15
    hardware_purchase_usd: float = 1500.0
    useful_lifespan_hours: float = 10950.0  # ~3 years @ 10 hrs/day

    def compute_incremental_cost(self, inference_ms: float, utilization_ratio: float = 1.0) -> Tuple[float, float]:
        """Return (electricity_usd, amortized_hardware_usd) for `inference_ms` active time."""
        if inference_ms <= 0:
            return 0.0, 0.0
        hours = inference_ms / 3_600_000.0
        delta_watts = max(0.0, (self.watts_under_load - self.watts_idle) * max(0.0, min(1.0, utilization_ratio)))
        kwh = (delta_watts / 1000.0) * hours
        energy_usd = kwh * self.electricity_usd_per_kwh

        hw_hourly = self.hardware_purchase_usd / max(1.0, self.useful_lifespan_hours)
        amortized_hw_usd = hw_hourly * hours * max(0.0, min(1.0, utilization_ratio))
        return energy_usd, amortized_hw_usd


@dataclass
class CostBreakdown:
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    api_cost_usd: float = 0.0
    local_energy_cost_usd: float = 0.0
    local_hardware_amortization_usd: float = 0.0
    total_cost_usd: float = 0.0
    cpu_utilization_pct: Optional[float] = None
    memory_rss_mb: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def compute_api_cost_usd(
    model: str,
    input_tokens: int,
    output_tokens: int,
    custom_pricing: Optional[Dict[str, Tuple[float, float]]] = None,
) -> float:
    """Compute cloud token USD cost from normalized model identifier."""
    pricing = custom_pricing or MODEL_PRICING_PER_1M
    clean_model = (model or "").split(":", 1)[-1].strip().lower()
    rates = pricing.get(clean_model)
    if rates is None:
        # Substring fallback for dated model tags (e.g. gpt-4o-mini-2024-07-18)
        for key, pair in pricing.items():
            if clean_model.startswith(key):
                rates = pair
                break
    if rates is None:
        return 0.0
    in_rate, out_rate = rates
    return ((max(0, input_tokens) / 1_000_000.0) * in_rate) + (
        (max(0, output_tokens) / 1_000_000.0) * out_rate
    )


def compute_local_inference_cost(
    model: str,
    inference_ms: float,
    input_tokens: int = 0,
    output_tokens: int = 0,
    power_profile: Optional[LocalHardwarePowerProfile] = None,
    utilization_ratio: float = 1.0,
    cpu_utilization_pct: Optional[float] = None,
    memory_rss_mb: Optional[float] = None,
) -> CostBreakdown:
    profile = power_profile or LocalHardwarePowerProfile()
    energy_usd, hw_usd = profile.compute_incremental_cost(inference_ms, utilization_ratio=utilization_ratio)
    total = energy_usd + hw_usd
    return CostBreakdown(
        provider="ollama",
        model=model,
        input_tokens=max(0, int(input_tokens)),
        output_tokens=max(0, int(output_tokens)),
        api_cost_usd=0.0,
        local_energy_cost_usd=round(energy_usd, 10),
        local_hardware_amortization_usd=round(hw_usd, 10),
        total_cost_usd=round(total, 10),
        cpu_utilization_pct=cpu_utilization_pct,
        memory_rss_mb=memory_rss_mb,
    )


def summarize_costs(records: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Aggregate inference costs across a benchmark run.
    `cost_per_successful_task_usd` is `None` when 0 tasks succeeded (fail-closed, never divide by zero).
    """
    items = list(records)
    total_tasks = len(items)
    if total_tasks == 0:
        return {
            "total_tasks": 0,
            "successful_tasks": 0,
            "total_input_tokens": 0,
            "total_output_tokens": 0,
            "avg_input_tokens": 0.0,
            "avg_output_tokens": 0.0,
            "total_api_cost_usd": 0.0,
            "total_local_energy_cost_usd": 0.0,
            "total_local_hardware_cost_usd": 0.0,
            "total_cost_usd": 0.0,
            "cost_per_task_usd": 0.0,
            "cost_per_successful_task_usd": None,
        }

    successful = sum(1 for r in items if bool(r.get("passed")))
    in_tok = sum(int((r.get("cost") or {}).get("input_tokens", 0)) for r in items)
    out_tok = sum(int((r.get("cost") or {}).get("output_tokens", 0)) for r in items)
    api_cost = sum(float((r.get("cost") or {}).get("api_cost_usd", 0.0)) for r in items)
    energy_cost = sum(float((r.get("cost") or {}).get("local_energy_cost_usd", 0.0)) for r in items)
    hw_cost = sum(float((r.get("cost") or {}).get("local_hardware_amortization_usd", 0.0)) for r in items)
    total_cost = sum(float((r.get("cost") or {}).get("total_cost_usd", 0.0)) for r in items)

    return {
        "total_tasks": total_tasks,
        "successful_tasks": successful,
        "total_input_tokens": in_tok,
        "total_output_tokens": out_tok,
        "avg_input_tokens": round(in_tok / total_tasks, 2),
        "avg_output_tokens": round(out_tok / total_tasks, 2),
        "total_api_cost_usd": round(api_cost, 6),
        "total_local_energy_cost_usd": round(energy_cost, 6),
        "total_local_hardware_cost_usd": round(hw_cost, 6),
        "total_cost_usd": round(total_cost, 6),
        "cost_per_task_usd": round(total_cost / total_tasks, 8),
        "cost_per_successful_task_usd": round(total_cost / successful, 8) if successful > 0 else None,
    }
