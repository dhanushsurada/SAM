"""
Adapter Contract & Fairness Guardrails

Defines a uniform execution contract across SAM, OpenAI, LangGraph, AutoGen, and CrewAI
and enforces fair comparison invariants (dataset version match, execution mode parity,
no comparing router-only latency against complete end-to-end cloud inference latency).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Dict, List


class AgentAdapter(ABC):
    name: str = "base"
    system_type: str = "unknown"
    execution_mode: str = "live"

    @abstractmethod
    def healthcheck(self) -> Dict[str, Any]:
        """Return {'available': bool, 'status': str, 'model': str, 'detail': str}."""

    @abstractmethod
    def run_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute one benchmark task and return standardized raw result dict:
        {
          'status': 'ok' | 'error' | 'timeout' | 'not_configured' | 'dependency_missing' | 'skipped',
          'output_text': str,
          'structured_output': dict,
          'latencies': StageLatencies.to_dict(),
          'cost': CostBreakdown.to_dict(),
          'error': Optional[str],
        }
        """


def validate_fair_comparison(baseline_run: Dict[str, Any], candidate_run: Dict[str, Any]) -> List[str]:
    """
    Validate whether two benchmark runs are comparable on equal footing.
    Returns a list of fairness warnings / blocks.
    """
    warnings: List[str] = []
    m_base = baseline_run.get("metadata") or {}
    m_cand = candidate_run.get("metadata") or {}

    if m_base.get("dataset_sha256_prefix") != m_cand.get("dataset_sha256_prefix"):
        warnings.append(
            f"DATASET_MISMATCH: {m_base.get('adapter')} dataset ({m_base.get('dataset_sha256_prefix')}) "
            f"!= {m_cand.get('adapter')} dataset ({m_cand.get('dataset_sha256_prefix')})."
        )

    if m_base.get("execution_mode") != m_cand.get("execution_mode"):
        warnings.append(
            f"EXECUTION_MODE_MISMATCH: {m_base.get('adapter')} ran in {m_base.get('execution_mode')!r} "
            f"while {m_cand.get('adapter')} ran in {m_cand.get('execution_mode')!r}."
        )

    for label, run in ((m_base.get("adapter", "baseline"), baseline_run), (m_cand.get("adapter", "candidate"), candidate_run)):
        lat = run.get("latency") or {}
        total_cnt = (lat.get("total_ms") or {}).get("count") or 0
        routing_cnt = (lat.get("routing_ms") or {}).get("count") or 0
        if routing_cnt > 0 and total_cnt == 0:
            warnings.append(
                f"INVALID_ROUTER_ONLY_COMPARISON: {label} reported routing_ms without end-to-end total_ms."
            )

    if m_base.get("os") != m_cand.get("os") or m_base.get("hardware") != m_cand.get("hardware"):
        warnings.append(
            "ENVIRONMENT_DIFF: Hardware or OS configuration differs between compared runs; "
            "note hardware differences when interpreting local latency."
        )

    return warnings
