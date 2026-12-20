"""
External Orchestration Framework Adapters (LangGraph, AutoGen, CrewAI)

Provides pluggable adapters against identical benchmark tasks. When the corresponding
Python package isn't installed in the active environment, each adapter returns an
explicit `dependency_missing` result rather than synthesizing placeholder metrics.
"""

from __future__ import annotations

import importlib.util
from typing import Any, Dict

from benchmarks.adapters.base import AgentAdapter
from benchmarks.metrics.cost import CostBreakdown
from benchmarks.metrics.latency import StageLatencies


class _OptionalFrameworkAdapter(AgentAdapter):
    package_name: str = ""
    install_hint: str = ""

    def __init__(self, model: str = "gpt-4o-mini", execution_mode: str = "live"):
        self.model = model
        self.execution_mode = execution_mode

    def _is_installed(self) -> bool:
        return importlib.util.find_spec(self.package_name) is not None

    def healthcheck(self) -> Dict[str, Any]:
        if not self._is_installed():
            return {
                "available": False,
                "status": "dependency_missing",
                "model": self.model,
                "detail": f"Optional framework `{self.package_name}` not installed ({self.install_hint}).",
            }
        return {
            "available": True,
            "status": "configured",
            "model": self.model,
            "detail": f"Framework `{self.package_name}` detected.",
        }

    def run_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        if not self._is_installed():
            return {
                "status": "dependency_missing",
                "output_text": "",
                "structured_output": {},
                "latencies": StageLatencies().to_dict(),
                "cost": CostBreakdown(provider=self.name.lower(), model=self.model).to_dict(),
                "error": f"Package `{self.package_name}` not installed. Install with: {self.install_hint}",
            }
        return {
            "status": "not_configured",
            "output_text": "",
            "structured_output": {},
            "latencies": StageLatencies().to_dict(),
            "cost": CostBreakdown(provider=self.name.lower(), model=self.model).to_dict(),
            "error": f"Live graph/agent executor for {self.name} requires provider API credentials and task wiring.",
        }


class LangGraphAdapter(_OptionalFrameworkAdapter):
    name = "LangGraph"
    system_type = "agent_graph_orchestrator"
    package_name = "langgraph"
    install_hint = "pip install langgraph langchain-openai"


class AutoGenAdapter(_OptionalFrameworkAdapter):
    name = "AutoGen"
    system_type = "multi_agent_workflow"
    package_name = "autogen_agentchat"
    install_hint = "pip install autogen-agentchat autogen-ext[openai]"


class CrewAIAdapter(_OptionalFrameworkAdapter):
    name = "CrewAI"
    system_type = "role_based_task_coordination"
    package_name = "crewai"
    install_hint = "pip install crewai"


def build_adapter(name: str, **kwargs: Any) -> AgentAdapter:
    key = name.strip().lower()
    if key == "sam":
        from benchmarks.adapters.sam_adapter import SAMAdapter

        return SAMAdapter(**kwargs)
    if key in ("openai", "openai-agent"):
        from benchmarks.adapters.openai_adapter import OpenAIAgentAdapter

        return OpenAIAgentAdapter(**kwargs)
    if key == "langgraph":
        return LangGraphAdapter(**kwargs)
    if key == "autogen":
        return AutoGenAdapter(**kwargs)
    if key == "crewai":
        return CrewAIAdapter(**kwargs)
    raise ValueError(f"Unknown benchmark adapter: {name!r}")
