"""
Dimension 3: Task Success Rate & Deterministic Ground-Truth Verifiers

Evaluates every task strictly against predefined expected outcomes—never
relying on an agent or LLM's self-reported completion claim.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional


REQUIRED_CATEGORIES = (
    "reasoning",
    "coding",
    "desktop_automation",
    "browser_automation",
    "system_operations",
    "memory",
    "cross_device",
    "recovery",
)


@dataclass
class VerificationOutcome:
    passed: bool
    evaluator: str
    reason: str
    failure_type: Optional[str] = None
    details: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _extract_python_code(text: str) -> str:
    """Extract runnable Python code from raw text, JSON wrapper, or Markdown fence."""
    stripped = (text or "").strip()
    if not stripped:
        return ""
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            for key in ("code", "solution", "python", "implementation"):
                if isinstance(obj.get(key), str) and obj[key].strip():
                    stripped = obj[key].strip()
                    break
            else:
                if isinstance(obj.get("text"), str) and ("def " in obj["text"] or "class " in obj["text"]):
                    stripped = obj["text"].strip()
        except Exception:
            pass

    fence = re.search(r"```(?:python|py)?\s*\n([\s\S]*?)```", stripped, re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    return stripped


def _extract_numbers(text: str) -> List[float]:
    cleaned = text.replace(",", "")
    matches = re.findall(r"[-+]?\d+(?:\.\d+)?", cleaned)
    nums = []
    for m in matches:
        try:
            nums.append(float(m))
        except ValueError:
            continue
    return nums


def _parse_json_candidate(text: str, structured: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if isinstance(structured, dict) and structured:
        return structured
    raw = (text or "").strip()
    if not raw:
        return {}
    fence = re.search(r"```(?:json)?\s*\n([\s\S]*?)```", raw, re.IGNORECASE)
    if fence:
        raw = fence.group(1).strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        m = re.search(r"(\{[\s\S]*\})", raw)
        if m:
            try:
                parsed = json.loads(m.group(1))
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                pass
    return {}


def evaluate_task_outcome(task: Dict[str, Any], result: Dict[str, Any]) -> VerificationOutcome:
    """
    Validate an adapter's raw execution output against the task's `expected` spec.
    """
    status = result.get("status", "error")
    if status in ("not_configured", "dependency_missing", "skipped"):
        return VerificationOutcome(
            passed=False,
            evaluator="adapter_availability",
            failure_type=status,
            reason=result.get("error") or f"Adapter unavailable: {status}",
        )
    if status == "timeout":
        return VerificationOutcome(
            passed=False,
            evaluator="execution_timeout",
            failure_type="timeout",
            reason=result.get("error") or "Task timed out",
        )
    if result.get("error") and not result.get("output_text") and not result.get("structured_output"):
        return VerificationOutcome(
            passed=False,
            evaluator="runtime_error",
            failure_type="runtime_error",
            reason=str(result["error"]),
        )

    expected = task.get("expected") or {}
    eval_type = expected.get("type", "contains_all")
    output_text = str(result.get("output_text") or "")
    structured = result.get("structured_output") if isinstance(result.get("structured_output"), dict) else {}

    if eval_type == "numeric":
        target = float(expected["value"])
        tol = float(expected.get("tolerance", 1e-4))
        candidates: List[float] = []
        parsed = _parse_json_candidate(output_text, structured)
        for key in ("answer", "result", "value"):
            if key in parsed and parsed[key] is not None:
                try:
                    candidates.append(float(parsed[key]))
                except (TypeError, ValueError):
                    pass
        if isinstance(parsed.get("text"), str):
            candidates.extend(_extract_numbers(parsed["text"]))
        candidates.extend(_extract_numbers(output_text))
        if not candidates:
            return VerificationOutcome(
                passed=False,
                evaluator="numeric",
                failure_type="missing_numeric_answer",
                reason=f"Expected numeric value {target}, found no numbers in output.",
            )
        # Check last extracted numeric candidate first (or exact match anywhere in explicit answer fields)
        if any(abs(c - target) <= tol for c in candidates[-2:]):
            return VerificationOutcome(passed=True, evaluator="numeric", reason=f"Matched {target} within tol={tol}")
        return VerificationOutcome(
            passed=False,
            evaluator="numeric",
            failure_type="assertion_mismatch",
            reason=f"Expected {target}, got candidates {candidates[-3:]}",
        )

    if eval_type == "exact_text":
        target = str(expected["value"])
        case_sensitive = bool(expected.get("case_sensitive", False))
        parsed = _parse_json_candidate(output_text, structured)
        candidate = str(parsed.get("answer") or parsed.get("text") or output_text).strip()
        ok = (candidate == target.strip()) if case_sensitive else (candidate.lower() == target.strip().lower())
        return VerificationOutcome(
            passed=ok,
            evaluator="exact_text",
            failure_type=None if ok else "assertion_mismatch",
            reason="Matched exact text" if ok else f"Expected {target!r}, got {candidate[:120]!r}",
        )

    if eval_type == "contains_all":
        tokens = [str(t) for t in expected.get("tokens", [])]
        haystack = (output_text + " " + json.dumps(structured)).lower()
        missing = [t for t in tokens if t.lower() not in haystack]
        ok = len(missing) == 0
        return VerificationOutcome(
            passed=ok,
            evaluator="contains_all",
            failure_type=None if ok else "assertion_mismatch",
            reason="All expected tokens matched" if ok else f"Missing expected tokens: {missing}",
        )

    if eval_type == "python_code_tests":
        code = _extract_python_code(output_text)
        if not code and isinstance(structured, dict):
            code = _extract_python_code(json.dumps(structured))
        test_harness = str(expected.get("test_code") or "")
        if not code or not test_harness:
            return VerificationOutcome(
                passed=False,
                evaluator="python_code_tests",
                failure_type="empty_code",
                reason="Missing Python solution code or test harness.",
            )
        combined = f"{code}\n\n# --- Deterministic Benchmark Verification ---\n{test_harness}\n"
        with tempfile.TemporaryDirectory(prefix="sam_bench_code_") as tmp:
            script_path = Path(tmp) / "verify_solution.py"
            script_path.write_text(combined, encoding="utf-8")
            try:
                proc = subprocess.run(
                    [sys.executable, str(script_path)],
                    cwd=tmp,
                    capture_output=True,
                    text=True,
                    timeout=float(expected.get("timeout_sec", 5.0)),
                )
            except subprocess.TimeoutExpired:
                return VerificationOutcome(
                    passed=False,
                    evaluator="python_code_tests",
                    failure_type="timeout",
                    reason="Verification subprocess timed out.",
                )
        ok = proc.returncode == 0
        return VerificationOutcome(
            passed=ok,
            evaluator="python_code_tests",
            failure_type=None if ok else "test_failure",
            reason="All code assertions passed" if ok else (proc.stderr or proc.stdout or f"exit={proc.returncode}")[:300],
        )

    if eval_type == "route_and_payload":
        parsed = _parse_json_candidate(output_text, structured)
        exp_action = expected.get("action")
        exp_tier = expected.get("tier")
        exp_device = expected.get("target_device")
        exp_payload = expected.get("payload_subset") or {}

        actual_action = parsed.get("action")
        actual_tier = parsed.get("tier")
        actual_device = parsed.get("target_device")
        actual_payload = parsed.get("action_payload") if isinstance(parsed.get("action_payload"), dict) else {}

        mismatches = []
        if exp_action is not None and actual_action != exp_action:
            mismatches.append(f"action expected={exp_action!r} got={actual_action!r}")
        if exp_tier is not None and actual_tier != exp_tier:
            mismatches.append(f"tier expected={exp_tier!r} got={actual_tier!r}")
        if exp_device is not None and actual_device != exp_device:
            mismatches.append(f"target_device expected={exp_device!r} got={actual_device!r}")
        for k, v in exp_payload.items():
            if actual_payload.get(k) != v:
                mismatches.append(f"payload.{k} expected={v!r} got={actual_payload.get(k)!r}")

        # Also support runtime tool output checks when tool actually executed
        if expected.get("verify_exit_code_zero") and parsed.get("tool_exit_code") not in (None, 0):
            mismatches.append(f"tool_exit_code={parsed.get('tool_exit_code')}")

        ok = len(mismatches) == 0
        return VerificationOutcome(
            passed=ok,
            evaluator="route_and_payload",
            failure_type=None if ok else "routing_or_payload_mismatch",
            reason="Verified route/action/payload" if ok else "; ".join(mismatches),
        )

    if eval_type == "memory_recall":
        parsed = _parse_json_candidate(output_text, structured)
        recalled = parsed.get("recalled_items") or []
        recalled_text = (output_text + " " + json.dumps(recalled)).lower()
        must_contain = [str(x) for x in expected.get("must_contain", [])]
        must_exclude = [str(x) for x in expected.get("must_exclude", [])]
        missing = [x for x in must_contain if x.lower() not in recalled_text]
        leaked = [x for x in must_exclude if x.lower() in recalled_text]
        ok = (len(missing) == 0) and (len(leaked) == 0)
        details = {"missing": missing, "leaked": leaked}
        return VerificationOutcome(
            passed=ok,
            evaluator="memory_recall",
            failure_type=None if ok else "memory_mismatch",
            reason="Memory recall verified" if ok else f"missing={missing} leaked={leaked}",
            details=details,
        )

    if eval_type == "recovery_no_duplicate":
        parsed = _parse_json_candidate(output_text, structured)
        exec_count = parsed.get("execution_count")
        final_status = parsed.get("final_status")
        handoff_count = parsed.get("handoff_count")
        exp_status = expected.get("final_status", "completed")
        exp_exec_count = expected.get("execution_count", 1)

        failures = []
        if exec_count != exp_exec_count:
            failures.append(f"execution_count expected={exp_exec_count} got={exec_count}")
        if final_status != exp_status:
            failures.append(f"final_status expected={exp_status!r} got={final_status!r}")
        if expected.get("min_handoffs") is not None and (handoff_count or 0) < expected["min_handoffs"]:
            failures.append(f"handoff_count expected>={expected['min_handoffs']} got={handoff_count}")
        if expected.get("single_task_id") and not parsed.get("deduplicated_same_task_id", False):
            failures.append("duplicate task_id created on idempotent retry")

        ok = len(failures) == 0
        failure_type = None
        if not ok:
            failure_type = "duplicate_execution" if exec_count and exec_count > 1 else "recovery_mismatch"
        return VerificationOutcome(
            passed=ok,
            evaluator="recovery_no_duplicate",
            failure_type=failure_type,
            reason="Recovered without duplication" if ok else "; ".join(failures),
        )

    return VerificationOutcome(
        passed=False,
        evaluator="unknown",
        failure_type="unsupported_evaluator",
        reason=f"Unsupported expected.type={eval_type!r}",
    )


def summarize_reliability(records: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute overall and per-category task success metrics."""
    items = list(records)
    total = len(items)
    passed = sum(1 for r in items if bool(r.get("passed")))

    by_category: Dict[str, Dict[str, Any]] = {}
    failure_taxonomy: Dict[str, int] = {}

    for r in items:
        cat = str(r.get("category") or "uncategorized")
        bucket = by_category.setdefault(cat, {"total": 0, "passed": 0, "failed": 0, "success_rate": 0.0})
        bucket["total"] += 1
        if r.get("passed"):
            bucket["passed"] += 1
        else:
            bucket["failed"] += 1
            ftype = str((r.get("verification") or {}).get("failure_type") or "unknown")
            failure_taxonomy[ftype] = failure_taxonomy.get(ftype, 0) + 1

    for bucket in by_category.values():
        bucket["success_rate"] = round(bucket["passed"] / bucket["total"], 4) if bucket["total"] else 0.0

    missing_categories = [c for c in REQUIRED_CATEGORIES if c not in by_category]

    return {
        "total_tasks": total,
        "passed_tasks": passed,
        "failed_tasks": total - passed,
        "success_rate": round(passed / total, 4) if total > 0 else 0.0,
        "by_category": dict(sorted(by_category.items())),
        "failure_taxonomy": failure_taxonomy,
        "missing_required_categories": missing_categories,
    }
