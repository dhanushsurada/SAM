"""Benchmark execution adapters for SAM and external agent platforms."""

from benchmarks.adapters.base import AgentAdapter, validate_fair_comparison
from benchmarks.adapters.sam_adapter import SAMAdapter
from benchmarks.adapters.openai_adapter import OpenAIAgentAdapter
from benchmarks.adapters.framework_adapters import (
    LangGraphAdapter,
    AutoGenAdapter,
    CrewAIAdapter,
    build_adapter,
)

__all__ = [
    "AgentAdapter",
    "validate_fair_comparison",
    "SAMAdapter",
    "OpenAIAgentAdapter",
    "LangGraphAdapter",
    "AutoGenAdapter",
    "CrewAIAdapter",
    "build_adapter",
]
