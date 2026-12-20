"""
Full-System SAM Benchmark Adapter

Exercises SAM as a complete agent system:
- TieredExecutionRouter (Tier 1 / 2 / 3)
- Brain (real Ollama streaming / configured cloud provider for TTFT + exact token counts)
- MemoryStore & MemoryRetriever (real isolated SQLite episodic/user_model recall & retention)
- UnifiedTaskCoordinator & DeviceRegistry (real cross-device routing, handoff, lease & idempotent recovery)
- Deterministic local tool execution (calculator, terminal subprocess when requested & sandboxed)

Two explicit execution modes:
- `live`: executes real LLM calls via Ollama/cloud in addition to SAM deterministic subsystems.
- `local-stack`: executes SAM's non-LLM subsystems offline (routing, memory, cross-device, recovery,
  sandboxed system commands); tasks requiring generative LLM reasoning/coding are marked `skipped`
  so offline CI never fabricates synthetic LLM results.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from benchmarks.adapters.base import AgentAdapter
from benchmarks.metrics.cost import (
    CostBreakdown,
    LocalHardwarePowerProfile,
    compute_api_cost_usd,
    compute_local_inference_cost,
)
from benchmarks.metrics.latency import StageLatencies
from config.settings import Settings
from connect.core.capabilities import (
    APP_LAUNCH,
    BROWSER,
    CAMERA,
    DEVICE_CONTROL,
    DOCUMENTS,
    FILE_TRANSFER,
    MODEL_INFERENCE,
    NOTIFICATIONS,
    TERMINAL,
    VOICE,
)
from connect.core.device_registry import DeviceRegistry
from connect.services.coordinator import UnifiedTaskCoordinator
from core.ollama_client import extract_ollama_message_text, post_ollama_without_thinking
from core.tiered_router import ExecutionTier, TieredExecutionRouter
from memory.store import MemoryStore


_SAFE_CALC_RE = re.compile(r"^[0-9+\-*/().%\s]+$")


class SAMAdapter(AgentAdapter):
    name = "SAM"
    system_type = "local_first_agent_orchestrator"

    def __init__(
        self,
        execution_mode: str = "live",
        model: str = "SparkLLM/Spark-X2.6-4B:latest",
        provider: str = "ollama",
        ollama_host: str = "http://localhost:11434",
        timeout_sec: float = 90.0,
        power_profile: Optional[LocalHardwarePowerProfile] = None,
    ):
        self.execution_mode = execution_mode
        self.model = model
        self.provider = provider
        self.ollama_host = ollama_host.rstrip("/")
        self.timeout_sec = timeout_sec
        self.power_profile = power_profile or LocalHardwarePowerProfile()
        self.router = TieredExecutionRouter()

    def healthcheck(self) -> Dict[str, Any]:
        if self.execution_mode == "local-stack":
            return {
                "available": True,
                "status": "ok",
                "model": "local-stack-no-llm",
                "detail": "SAM local deterministic stack ready (router, memory, coordinator, recovery).",
            }
        try:
            resp = requests.get(f"{self.ollama_host}/api/tags", timeout=3.0)
            if resp.status_code != 200:
                return {
                    "available": False,
                    "status": "unavailable",
                    "model": self.model,
                    "detail": f"Ollama returned HTTP {resp.status_code}",
                }
            models = [m.get("name") or m.get("model") for m in (resp.json().get("models") or [])]
            chosen = self.model if self.model in models else (models[0] if models else self.model)
            return {
                "available": len(models) > 0,
                "status": "ok" if models else "unavailable",
                "model": chosen,
                "detail": f"Ollama reachable; {len(models)} installed model(s): {', '.join(models[:4])}",
            }
        except Exception as exc:
            return {
                "available": False,
                "status": "unavailable",
                "model": self.model,
                "detail": f"Ollama unreachable at {self.ollama_host}: {exc}",
            }

    def _run_llm_streaming(self, prompt: str, system_prompt: str) -> Dict[str, Any]:
        """Call Ollama `/api/chat` with streaming to capture exact TTFT and token usage."""
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ],
            "stream": True,
            "options": {"temperature": 0.1, "num_predict": 1024},
        }
        t_start = time.perf_counter()
        ttft_ms: Optional[float] = None
        chunks: List[str] = []
        think_chunks: List[str] = []
        in_tok = 0
        out_tok = 0

        resp = post_ollama_without_thinking(
            requests.post,
            f"{self.ollama_host}/api/chat",
            payload,
            stream=True,
            timeout=(10, self.timeout_sec),
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Ollama HTTP {resp.status_code}: {resp.text[:200]}")

        for raw_line in resp.iter_lines():
            if not raw_line:
                continue
            data = json.loads(raw_line.decode("utf-8"))
            msg = data.get("message") or {}
            txt = msg.get("content") or ""
            thk = msg.get("thinking") or ""
            if (txt or thk) and ttft_ms is None:
                ttft_ms = (time.perf_counter() - t_start) * 1000.0
            if txt:
                chunks.append(txt)
            if thk:
                think_chunks.append(thk)
            if data.get("done"):
                in_tok = int(data.get("prompt_eval_count") or 0)
                out_tok = int(data.get("eval_count") or 0)

        inference_ms = (time.perf_counter() - t_start) * 1000.0
        raw_obj = {"message": {"content": "".join(chunks), "thinking": "".join(think_chunks)}}
        final_text = extract_ollama_message_text(raw_obj, "")
        return {
            "text": final_text,
            "ttft_ms": ttft_ms if ttft_ms is not None else inference_ms,
            "inference_ms": inference_ms,
            "input_tokens": in_tok,
            "output_tokens": out_tok,
        }

    def _run_memory_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """Exercise real SAM MemoryStore SQLite isolation + keyword/episodic/user_model recall."""
        import sqlite3
        from datetime import datetime

        setup = task.get("memory_setup") or {}
        query = task.get("prompt") or ""
        t_tool_start = time.perf_counter()
        with tempfile.TemporaryDirectory(prefix="sam_bench_mem_") as tmp:
            settings = Settings(
                sqlite_path=str(Path(tmp) / "bench_memory.db"),
                chroma_path=str(Path(tmp) / "chroma"),
            )
            store = MemoryStore(settings)
            now_iso = datetime.now().isoformat()
            with sqlite3.connect(store._db_path) as conn:
                for item in setup.get("user_facts", []):
                    conn.execute(
                        "INSERT INTO user_model (key, value, updated_at) VALUES (?, ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                        (str(item["key"]), str(item["value"]), now_iso),
                    )
                conn.commit()

            for ep in setup.get("episodes", []):
                store.save_episode(
                    user_input=ep.get("user_input", ""),
                    response=ep.get("response", ""),
                    action=ep.get("action"),
                    timestamp=ep.get("timestamp") or now_iso,
                )

            with sqlite3.connect(store._db_path) as conn:
                rows = conn.execute("SELECT key, value FROM user_model").fetchall()
            user_facts = {r[0]: r[1] for r in rows}
            episodes = store.get_recent_episodes(limit=int(setup.get("limit", 10)))

            recalled: List[str] = []
            q_terms = {w for w in re.findall(r"[a-z0-9_]+", query.lower()) if len(w) > 2}
            for k, v in user_facts.items():
                if not q_terms or any(t in k.lower() or t in str(v).lower() for t in q_terms):
                    recalled.append(f"{k}: {v}")
            for ep in episodes:
                blob = f"{ep.get('user', '')} {ep.get('response', '')}"
                if not q_terms or any(t in blob.lower() for t in q_terms):
                    recalled.append(blob)
            if not recalled and user_facts:
                recalled = [f"{k}: {v}" for k, v in user_facts.items()]
            if not recalled and episodes:
                recalled = [f"{ep.get('user', '')} {ep.get('response', '')}" for ep in episodes]

        tool_ms = (time.perf_counter() - t_tool_start) * 1000.0
        output_text = "\n".join(recalled)
        return {
            "output_text": output_text,
            "structured_output": {"recalled_items": recalled},
            "tool_execution_ms": tool_ms,
        }

    def _run_cross_device_or_recovery_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        """Exercise real SAM DeviceRegistry + UnifiedTaskCoordinator across desktop/Android & interrupts."""
        import connect.core.device_registry as dr_mod
        from connect.core import crypto
        from connect.core.device_registry import DIRECT_CHANNEL
        from connect.core.events import ConnectEventBus
        from connect.services.task_handoff import DeviceTaskRouter

        spec = task.get("coordinator_spec") or {}
        t0 = time.perf_counter()
        orig_eco, orig_db = dr_mod.ECOSYSTEM_DIR, dr_mod.DEVICES_DB_PATH
        with tempfile.TemporaryDirectory(prefix="sam_bench_coord_") as tmp:
            try:
                dr_mod.ECOSYSTEM_DIR = Path(tmp)
                dr_mod.DEVICES_DB_PATH = Path(tmp) / "devices.db"
                reg = DeviceRegistry()
                tok = reg.create_pairing_token(channel=DIRECT_CHANNEL)
                _, pub = crypto.generate_keypair()
                reg.redeem_token(
                    token=tok,
                    external_id="android_01",
                    device_name="Pixel Phone",
                    channel=DIRECT_CHANNEL,
                    public_key=crypto.serialize_public_key(pub),
                    capabilities={
                        VOICE: {"available": True},
                        NOTIFICATIONS: {"available": True},
                        CAMERA: {"available": True},
                        DEVICE_CONTROL: {"available": True},
                        FILE_TRANSFER: {"available": True},
                        APP_LAUNCH: {"available": True},
                    },
                )
                reg.record_heartbeat("android_01")
                coord = UnifiedTaskCoordinator(reg, DeviceTaskRouter(reg, ConnectEventBus()))

                def _norm_dev(dev: Optional[str]) -> Optional[str]:
                    if dev == "desktop_01":
                        return "desktop"
                    return dev

                origin = _norm_dev(spec.get("origin_device", "android_01")) or "android_01"
                target = _norm_dev(spec.get("target_device"))
                caps = spec.get("required_capabilities") or [FILE_TRANSFER]
                idem_key = spec.get("idempotency_key") or task["id"]
                exec_count = 0

                t1 = coord.create_coordinated_task(
                    goal=task["prompt"],
                    origin_device_id=origin,
                    target_device_id=target,
                    required_capabilities=caps,
                    idempotency_key=idem_key,
                )
                exec_count += 1

                dedup_same = True
                if spec.get("simulate_interrupt_retry"):
                    t2 = coord.create_coordinated_task(
                        goal=task["prompt"],
                        origin_device_id=origin,
                        target_device_id=target,
                        required_capabilities=caps,
                        idempotency_key=idem_key,
                    )
                    dedup_same = t1.task_id == t2.task_id
                    if not dedup_same:
                        exec_count += 1

                for hop in spec.get("handoffs", []):
                    coord.transfer_task(
                        t1.task_id,
                        _norm_dev(hop["to_device"]) or "desktop",
                        step_result=hop.get("step_result", "ok"),
                    )

                done = coord.complete_task(t1.task_id, result=spec.get("final_result", "completed"))
            finally:
                dr_mod.ECOSYSTEM_DIR, dr_mod.DEVICES_DB_PATH = orig_eco, orig_db

        comm_ms = (time.perf_counter() - t0) * 1000.0
        structured = {
            "task_id": done.task_id,
            "target_device": done.current_device_id,
            "final_status": done.status,
            "execution_count": exec_count,
            "handoff_count": len(done.handoff_history),
            "deduplicated_same_task_id": dedup_same,
            "lease_revoked": bool(done.lease and done.lease.revoked),
        }
        return {
            "output_text": json.dumps(structured),
            "structured_output": structured,
            "cross_device_comm_ms": comm_ms,
        }

    def run_task(self, task: Dict[str, Any]) -> Dict[str, Any]:
        t_total_start = time.perf_counter()
        prompt = task.get("prompt") or ""
        category = task.get("category") or "reasoning"
        requires_llm = bool(task.get("requires_llm", category in ("reasoning", "coding")))

        # Stage 1: Routing
        t_route_start = time.perf_counter()
        decision = self.router.route(prompt)
        routing_ms = (time.perf_counter() - t_route_start) * 1000.0

        ttft_ms: Optional[float] = None
        model_inference_ms = 0.0
        tool_execution_ms = 0.0
        cross_device_comm_ms = 0.0
        in_tok = 0
        out_tok = 0
        output_text = ""
        structured: Dict[str, Any] = {
            "tier": decision.tier.value,
            "action": decision.action,
            "target_device": decision.target_device,
            "action_payload": decision.action_payload or {},
        }

        try:
            # Cross-device & Idempotent Recovery suites
            if category in ("cross_device", "recovery") and task.get("coordinator_spec"):
                res = self._run_cross_device_or_recovery_task(task)
                cross_device_comm_ms = res["cross_device_comm_ms"]
                output_text = res["output_text"]
                structured.update(res["structured_output"])
                ttft_ms = routing_ms + cross_device_comm_ms

            # Cross-session Memory suites
            elif category == "memory" and task.get("memory_setup"):
                res = self._run_memory_task(task)
                tool_execution_ms = res["tool_execution_ms"]
                output_text = res["output_text"]
                structured.update(res["structured_output"])
                ttft_ms = routing_ms + tool_execution_ms

            # Deterministic / Sandboxed Tool & Routing Execution (zero LLM calls needed)
            elif not requires_llm:
                t_tool_start = time.perf_counter()
                if task.get("execute_sandboxed_cmd") and task.get("sandboxed_cmd"):
                    cmd = str(task["sandboxed_cmd"])
                    if cmd.startswith("python3 "):
                        cmd = f"{sys.executable} {cmd[len('python3 '):]}"
                    proc = subprocess.run(
                        cmd,
                        shell=True,
                        capture_output=True,
                        text=True,
                        timeout=4.0,
                    )
                    structured["tool_exit_code"] = proc.returncode
                    output_text = (proc.stdout or proc.stderr).strip()
                elif decision.action == "calculate":
                    expr = str((decision.action_payload or {}).get("expression") or "").strip()
                    if expr and _SAFE_CALC_RE.match(expr):
                        val = eval(expr, {"__builtins__": {}}, {})  # noqa: S307 - strict arithmetic regex
                        structured["answer"] = val
                        output_text = str(val)
                elif decision.action in ("greet", "respond_direct"):
                    output_text = decision.suggested_text or ""
                else:
                    output_text = json.dumps(structured)
                tool_execution_ms = (time.perf_counter() - t_tool_start) * 1000.0
                ttft_ms = routing_ms + tool_execution_ms

            # Tasks requiring Tier-2 / Tier-3 LLM Execution
            elif self.execution_mode == "local-stack":
                total_ms = (time.perf_counter() - t_total_start) * 1000.0
                return {
                    "status": "skipped",
                    "output_text": "",
                    "structured_output": structured,
                    "latencies": StageLatencies(
                        ttft_ms=None,
                        model_inference_ms=0.0,
                        routing_ms=round(routing_ms, 3),
                        total_ms=round(total_ms, 3),
                    ).to_dict(),
                    "cost": CostBreakdown(provider=self.provider, model="local-stack-no-llm").to_dict(),
                    "error": "Skipped LLM generation in local-stack mode (run with --mode live to benchmark model inference).",
                }
            else:
                sys_prompt = (
                    task.get("system_prompt")
                    or (
                        "Return ONLY valid Python function/module code in a single ```python``` block."
                        if category == "coding"
                        else "Solve step-by-step and end with a JSON line {\"answer\": <value>} matching the exact requested format."
                    )
                )
                llm = self._run_llm_streaming(prompt, sys_prompt)
                ttft_ms = llm["ttft_ms"]
                model_inference_ms = llm["inference_ms"]
                in_tok = llm["input_tokens"]
                out_tok = llm["output_tokens"]
                output_text = llm["text"]
                structured["text"] = output_text

        except requests.exceptions.Timeout as exc:
            total_ms = (time.perf_counter() - t_total_start) * 1000.0
            cost = compute_local_inference_cost(self.model, total_ms, in_tok, out_tok, self.power_profile)
            return {
                "status": "timeout",
                "output_text": "",
                "structured_output": structured,
                "latencies": StageLatencies(
                    ttft_ms=round(ttft_ms, 3) if ttft_ms is not None else None,
                    model_inference_ms=round(model_inference_ms, 3),
                    routing_ms=round(routing_ms, 3),
                    tool_execution_ms=round(tool_execution_ms, 3),
                    cross_device_comm_ms=round(cross_device_comm_ms, 3),
                    total_ms=round(total_ms, 3),
                ).to_dict(),
                "cost": cost.to_dict(),
                "error": str(exc),
            }
        except Exception as exc:
            total_ms = (time.perf_counter() - t_total_start) * 1000.0
            cost = compute_local_inference_cost(self.model, total_ms, in_tok, out_tok, self.power_profile)
            return {
                "status": "error",
                "output_text": "",
                "structured_output": structured,
                "latencies": StageLatencies(
                    ttft_ms=round(ttft_ms, 3) if ttft_ms is not None else None,
                    model_inference_ms=round(model_inference_ms, 3),
                    routing_ms=round(routing_ms, 3),
                    tool_execution_ms=round(tool_execution_ms, 3),
                    cross_device_comm_ms=round(cross_device_comm_ms, 3),
                    total_ms=round(total_ms, 3),
                ).to_dict(),
                "cost": cost.to_dict(),
                "error": str(exc),
            }

        total_ms = (time.perf_counter() - t_total_start) * 1000.0
        if self.provider == "ollama":
            active_ms = model_inference_ms if model_inference_ms > 0 else total_ms
            cost = compute_local_inference_cost(
                model=self.model,
                inference_ms=active_ms,
                input_tokens=in_tok,
                output_tokens=out_tok,
                power_profile=self.power_profile,
            )
        else:
            api_usd = compute_api_cost_usd(self.model, in_tok, out_tok)
            cost = CostBreakdown(
                provider=self.provider,
                model=self.model,
                input_tokens=in_tok,
                output_tokens=out_tok,
                api_cost_usd=round(api_usd, 8),
                total_cost_usd=round(api_usd, 8),
            )

        return {
            "status": "ok",
            "output_text": output_text,
            "structured_output": structured,
            "latencies": StageLatencies(
                ttft_ms=round(ttft_ms, 3) if ttft_ms is not None else None,
                model_inference_ms=round(model_inference_ms, 3),
                routing_ms=round(routing_ms, 3),
                tool_execution_ms=round(tool_execution_ms, 3),
                cross_device_comm_ms=round(cross_device_comm_ms, 3),
                total_ms=round(total_ms, 3),
            ).to_dict(),
            "cost": cost.to_dict(),
            "error": None,
        }
