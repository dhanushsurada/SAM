"""Objective outcome scoring against predefined expectations (never self-reported)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List


@dataclass
class OutcomeCheck:
    """Result of deterministic verification against task ground truth."""

    passed: bool
    verifier_type: str
    reason: str
    details: Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _normalize_text(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def _verify_exact_or_contains(output_text: str, expected: Dict[str, Any]) -> OutcomeCheck:
    norm_out = _normalize_text(output_text)
    if "exact" in expected:
        target = _normalize_text(str(expected["exact"]))
        ok = norm_out == target
        return OutcomeCheck(ok, "exact_match", "Matched expected text" if ok else f"Expected {target!r}", {"output": output_text[:200]})
    must_contain = [str(s) for s in expected.get("must_contain", [])]
    case_sensitive = bool(expected.get("case_sensitive", False))
    haystack = output_text if case_sensitive else output_text.lower()
    missing = [s for s in must_contain if (s if case_sensitive else s.lower()) not in haystack]
    forbidden = [s for s in expected.get("must_not_contain", []) if (s if case_sensitive else s.lower()) in haystack]
    ok = not missing and not forbidden
    reason = "All required assertions matched" if ok else f"Missing={missing}, Forbidden={forbidden}"
    return OutcomeCheck(ok, "contains", reason, {"missing": missing, "forbidden": forbidden})


def _verify_regex(output_text: str, expected: Dict[str, Any]) -> OutcomeCheck:
    pattern = str(expected.get("pattern", ""))
    flags = 0 if expected.get("case_sensitive") else re.IGNORECASE | re.MULTILINE
    match = bool(re.search(pattern, output_text or "", flags=flags))
    return OutcomeCheck(match, "regex", "Regex matched" if match else f"Pattern {pattern!r} not found", {})


def _verify_json_fields(output_text: str, expected: Dict[str, Any]) -> OutcomeCheck:
    raw = (output_text or "").strip()
    if raw.startswith("```"):
        lines = [ln for ln in raw.splitlines() if not ln.strip().startswith("```")]
        raw = "\n".join(lines).strip()
    parsed = None
    try:
        parsed = json.loads(raw)
    except Exception:
        m = re.search(r"(\{[\s\S]*\}|\[[\s\S]*\])", raw)
        if m:
            try:
                parsed = json.loads(m.group(1))
            except Exception:
                parsed = None
    if not isinstance(parsed, dict):
        return OutcomeCheck(False, "json_fields", "Output did not parse as JSON object", {})

    required_keys = list(expected.get("required_keys", []))
    expected_values = dict(expected.get("expected_values", {}))
    missing = [k for k in required_keys if k not in parsed]
    mismatched = {k: (v, parsed.get(k)) for k, v in expected_values.items() if parsed.get(k) != v}
    ok = not missing and not mismatched
    return OutcomeCheck(
        ok,
        "json_fields",
        "JSON schema and values verified" if ok else f"Missing={missing}, Mismatched={mismatched}",
        {"missing": missing, "mismatched": mismatched},
    )


def _extract_python_code(text: str) -> str:
    clean = (text or "").strip()
    fence = re.search(r"```(?:python|py)?\s*\n([\s\S]*?)```", clean, flags=re.IGNORECASE)
    if fence:
        return fence.group(1).strip()
    return clean


def _verify_python_test(output_text: str, expected: Dict[str, Any]) -> OutcomeCheck:
    code = _extract_python_code(output_text)
    test_suite = str(expected.get("test_code", ""))
    if not code:
        return OutcomeCheck(False, "python_test", "Empty code output", {})

    timeout_s = float(expected.get("timeout_seconds", 8.0))
    with tempfile.TemporaryDirectory(prefix="sam_bench_code_") as tmpdir:
        script_path = Path(tmpdir) / "solution_and_tests.py"
        script_path.write_text(f"{code}\n\n{test_suite}\n", encoding="utf-8")
        try:
            proc = subprocess.run(
                [sys.executable, str(script_path)],
                cwd=tmpdir,
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            ok = proc.returncode == 0
            return OutcomeCheck(
                ok,
                "python_test",
                "Python assertions passed" if ok else f"Test failed (exit={proc.returncode})",
                {"stdout": proc.stdout[:300], "stderr": proc.stderr[:300]},
            )
        except subprocess.TimeoutExpired:
            return OutcomeCheck(False, "python_test", f"Execution timed out after {timeout_s}s", {})
        except Exception as exc:
            return OutcomeCheck(False, "python_test", f"Harness error: {exc}", {})


def _verify_state_check(trace_meta: Dict[str, Any], expected: Dict[str, Any]) -> OutcomeCheck:
    """Verify deterministic state checks (route tier, action, cross-device state, idempotency, files)."""
    checks: Dict[str, Any] = {}
    failures: List[str] = []

    for key in ("expected_action", "expected_tier", "expected_handoff_status", "expected_recovered_status"):
        if key in expected:
            meta_key = key.replace("expected_", "")
            actual = trace_meta.get(meta_key)
            target = expected[key]
            checks[key] = actual
            if actual != target:
                failures.append(f"{meta_key}: expected {target!r}, got {actual!r}")

    if "max_duplicate_tasks" in expected:
        actual_count = int(trace_meta.get("created_task_count", 0))
        limit = int(expected["max_duplicate_tasks"])
        checks["created_task_count"] = actual_count
        if actual_count > limit or actual_count == 0:
            failures.append(f"created_task_count={actual_count} outside [1, {limit}]")

    if "required_memory_hits" in expected:
        hits = [str(h).lower() for h in trace_meta.get("memory_hits", [])]
        joined = "\n".join(hits)
        for token in expected["required_memory_hits"]:
            if str(token).lower() not in joined:
                failures.append(f"memory hit missing token {token!r}")

    if "artifact_exists" in expected:
        artifact_path = trace_meta.get("artifact_path")
        ok_file = bool(artifact_path and Path(str(artifact_path)).exists())
        checks["artifact_exists"] = ok_file
        if not ok_file:
            failures.append("expected workspace artifact was not created")
        elif "artifact_contains" in expected:
            content = Path(str(artifact_path)).read_text(encoding="utf-8", errors="ignore")
            for sub in expected["artifact_contains"]:
                if str(sub) not in content:
                    failures.append(f"artifact missing substring {sub!r}")

    ok = not failures
    return OutcomeCheck(ok, "state_check", "All state assertions verified" if ok else "; ".join(failures), checks)


def evaluate_task_outcome(task: Dict[str, Any], adapter_result: Dict[str, Any]) -> OutcomeCheck:
    """
    Independently verify whether a benchmark task succeeded using its predefined
    `expected_outcome` specification. Adapter errors or skipped execution always fail
    verification rather than trusting model self-reports.
    """
    if adapter_result.get("status") != "completed":
        return OutcomeCheck(
            passed=False,
            verifier_type=str(task.get("expected_outcome", {}).get("type", "unknown")),
            reason=f"Execution did not complete (status={adapter_result.get('status')!r}: {adapter_result.get('error')})",
            details={"adapter_status": adapter_result.get("status")},
        )

    expected = task.get("expected_outcome") or {}
    verifier_type = expected.get("type", "contains")
    output_text = str(adapter_result.get("output_text") or "")
    trace_meta = dict(adapter_result.get("metadata") or {})

    if verifier_type in ("exact_match", "contains"):
        return _verify_exact_or_contains(output_text, expected)
    if verifier_type == "regex":
        return _verify_regex(output_text, expected)
    if verifier_type == "json_fields":
        return _verify_json_fields(output_text, expected)
    if verifier_type == "python_test":
        return _verify_python_test(output_text, expected)
    if verifier_type == "state_check":
        return _verify_state_check(trace_meta, expected)

    return OutcomeCheck(False, str(verifier_type), f"Unsupported verifier type: {verifier_type}", {})
