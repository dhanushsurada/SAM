"""
OpenAI Agent Reference Adapter

Executes the identical benchmark tasks against OpenAI's API (with streaming TTFT,
function/tool calling schema parity, exact input/output token counts, and USD cost).
Fails closed as `not_configured` if no API key is available in environment or SAM keystore.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any, Dict, List, Optional

import requests

from benchmarks.adapters.base import AgentAdapter
from benchmarks.metrics.cost import CostBreakdown, compute_api_cost_usd
from benchmarks.metrics.latency import StageLatencies
from core.cloud_providers import load_api_keys


OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "emit_agent_action",
            "description": "Select the desktop, browser, terminal, calculate, or cross-device action to satisfy the task.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "target_device": {"type": "string", "enum": ["desktop", "android"]},
                    "action_payload": {"type": "object"},
                    "text": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    }
]


class OpenAIAgentAdapter(AgentAdapter):
    name = "OpenAI-Agent"
    system_type = "cloud_agent_baseline"

    def __init__(
        self,
        model: str = "gpt-4o-mini",
        api_key: Optional[str] = None,
        endpoint: str = "https://api.openai.com/v1/chat/completions",
        timeout_sec: float = 60.0,
        execution_mode: str = "live",
    ):
        self.model = model
        self.endpoint = endpoint
        self.timeout_sec = timeout_sec
        self.execution_mode = execution_mode
        self._api_key = api_key or os.environ.get("OPENAI_API_KEY") or load_api_keys().get("openai")

    def healthcheck(self) -> Dict[str, Any]:
        if not self._api_key:
            return {
                "available": False,
                "status": "not_configured",
                "model": self.model,
                "detail": "OPENAI_API_KEY is not configured.",
            }
        return {
            "available": True,
            "status": "configured",
            "model": self.model,
            "detail": f"OpenAI adapter configured for {self.model}",
        }

    def run_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        if not self._api_key:
            return {
                "status": "not_configured",
                "output_text": "",
                "structured_output": {},
                "latencies": StageLatencies().to_dict(),
                "cost": CostBreakdown(provider="openai", model=self.model).to_dict(),
                "error": "OPENAI_API_KEY is not set; skipped live OpenAI comparison.",
            }

        t_start = time.perf_counter()
        category = task.get("category") or "reasoning"
        use_tools = category in ("desktop_automation", "browser_automation", "system_operations")

        sys_prompt = (
            "Return ONLY valid Python code inside ```python``` fences."
            if category == "coding"
            else "Solve concisely and return JSON with fields `answer`, `action`, `target_device`, and `action_payload` where applicable."
        )
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": task.get("prompt") or ""},
            ],
            "stream": True,
            "stream_options": {"include_usage": True},
            "temperature": 0.1,
        }
        if use_tools:
            payload["tools"] = OPENAI_TOOLS

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }

        ttft_ms: Optional[float] = None
        content_parts: List[str] = []
        tool_arg_parts: List[str] = []
        in_tok = 0
        out_tok = 0

        try:
            resp = requests.post(self.endpoint, headers=headers, json=payload, stream=True, timeout=self.timeout_sec)
            if resp.status_code != 200:
                total_ms = (time.perf_counter() - t_start) * 1000.0
                return {
                    "status": "error",
                    "output_text": "",
                    "structured_output": {},
                    "latencies": StageLatencies(total_ms=round(total_ms, 3)).to_dict(),
                    "cost": CostBreakdown(provider="openai", model=self.model).to_dict(),
                    "error": f"HTTP {resp.status_code}: {resp.text[:240]}",
                }

            for raw_line in resp.iter_lines():
                if not raw_line:
                    continue
                line = raw_line.decode("utf-8", errors="ignore")
                if not line.startswith("data: "):
                    continue
                data_str = line[6:].strip()
                if data_str == "[DONE]":
                    break
                chunk = json.loads(data_str)
                if chunk.get("usage"):
                    in_tok = int(chunk["usage"].get("prompt_tokens") or 0)
                    out_tok = int(chunk["usage"].get("completion_tokens") or 0)
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    txt = delta.get("content") or ""
                    if txt:
                        if ttft_ms is None:
                            ttft_ms = (time.perf_counter() - t_start) * 1000.0
                        content_parts.append(txt)
                    for tc in delta.get("tool_calls") or []:
                        fn = tc.get("function") or {}
                        args = fn.get("arguments") or ""
                        if args:
                            if ttft_ms is None:
                                ttft_ms = (time.perf_counter() - t_start) * 1000.0
                            tool_arg_parts.append(args)

        except requests.exceptions.Timeout as exc:
            total_ms = (time.perf_counter() - t_start) * 1000.0
            return {
                "status": "timeout",
                "output_text": "",
                "structured_output": {},
                "latencies": StageLatencies(total_ms=round(total_ms, 3)).to_dict(),
                "cost": CostBreakdown(provider="openai", model=self.model).to_dict(),
                "error": str(exc),
            }
        except Exception as exc:
            total_ms = (time.perf_counter() - t_start) * 1000.0
            return {
                "status": "error",
                "output_text": "",
                "structured_output": {},
                "latencies": StageLatencies(total_ms=round(total_ms, 3)).to_dict(),
                "cost": CostBreakdown(provider="openai", model=self.model).to_dict(),
                "error": str(exc),
            }

        total_ms = (time.perf_counter() - t_start) * 1000.0
        output_text = "".join(content_parts).strip()
        structured: Dict[str, Any] = {}
        if tool_arg_parts:
            try:
                structured = json.loads("".join(tool_arg_parts))
                if not output_text:
                    output_text = json.dumps(structured)
            except Exception:
                pass

        usd = compute_api_cost_usd(self.model, in_tok, out_tok)
        return {
            "status": "ok",
            "output_text": output_text,
            "structured_output": structured,
            "latencies": StageLatencies(
                ttft_ms=round(ttft_ms, 3) if ttft_ms is not None else round(total_ms, 3),
                model_inference_ms=round(total_ms, 3),
                routing_ms=0.0,
                total_ms=round(total_ms, 3),
            ).to_dict(),
            "cost": CostBreakdown(
                provider="openai",
                model=self.model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                api_cost_usd=round(usd, 8),
                total_cost_usd=round(usd, 8),
            ).to_dict(),
            "error": None,
        }
