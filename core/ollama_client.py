"""
Shared Ollama request helpers.

Disables implicit model chain-of-thought ("think": False) for thinking-capable
models (e.g. Spark-X2.6, Qwen3) so JSON tool calls and background helpers finish
sub-second instead of timing out, while gracefully retrying without "think" if
an older Ollama build or model rejects the parameter with HTTP 400.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Dict


def post_ollama_without_thinking(
    post_fn: Callable[..., Any],
    url: str,
    payload: Dict[str, Any],
    *,
    stream: bool = False,
    timeout: Any = 30,
) -> Any:
    """POST to an Ollama `/api/chat` or `/api/generate` endpoint with `think: False`."""
    req_payload = dict(payload)
    if "think" not in req_payload:
        req_payload["think"] = False

    kwargs: Dict[str, Any] = {"json": req_payload, "timeout": timeout}
    if stream:
        kwargs["stream"] = True

    response = post_fn(url, **kwargs)
    if (
        getattr(response, "status_code", None) == 400
        and "think" in (getattr(response, "text", "") or "").lower()
    ):
        fallback_payload = {k: v for k, v in req_payload.items() if k != "think"}
        fallback_kwargs: Dict[str, Any] = {"json": fallback_payload, "timeout": timeout}
        if stream:
            fallback_kwargs["stream"] = True
        response = post_fn(url, **fallback_kwargs)
    return response


def extract_ollama_message_text(raw: Dict[str, Any], default: str = "") -> str:
    """Return `message.content`, or recover gracefully from `message.thinking`."""
    if not isinstance(raw, dict):
        return default
    message = raw.get("message")
    if not isinstance(message, dict):
        return default
    content = (message.get("content") or "").strip()
    if content:
        return content

    thinking = (message.get("thinking") or "").strip()
    if thinking:
        json_match = re.search(r"(\{[\s\S]*\})", thinking)
        if json_match:
            return json_match.group(1).strip()
        lines = [ln.strip() for ln in thinking.splitlines() if ln.strip()]
        if lines:
            return lines[-1]
    return default
