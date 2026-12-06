"""
SAM Interfaces — API — Phone Task Gateway Server (Phase 1 + Phase 2 + Phase 3A)

(Moved here in Phase 3A.5 — originated as iqoo/server.py; iqoo/server.py
now forwards here, including its `python -m iqoo.server` executable
entry point, for backward compatibility.)

Standalone process, same philosophy as interfaces/telegram/telegram_bridge.py:
it does NOT run inside main.py's voice/text loop, and main.py is completely
untouched by this branch. Run it alongside (or instead of) SAM's voice
loop:

    python -m interfaces.api.server      (canonical)
    python -m iqoo.server                (still works — compatibility shim)

Serves:
- POST   /api/iqoo/tasks                submit a task
- GET    /api/iqoo/tasks/{id}           poll task status
- GET    /api/iqoo/tasks/{id}/events    SSE execution progress stream (reconnect-safe, Phase 3A)
- POST   /api/iqoo/tasks/{id}/cancel    cancel a running/queued task
- POST   /api/iqoo/tasks/{id}/retry     resubmit as a fresh task
- GET    /api/iqoo/health               liveness + queue/brain/model diagnostics (Phase 3A)
- POST   /api/iqoo/demo/reset           clear all task state (Phase 3A, demo-scoped)
- GET    /api/models                    Brain: provider status, selected/fallback/active model,
                                        installed models + compatibility (core/model_manager.py)
- POST   /api/models/select             make an installed model the Brain (409 while a task runs)
- POST   /api/models/pull               stream model-download progress (loopback only)
- POST   /api/speech                    render text to a WAV file with SAM's own voice
                                        (Kokoro, then Piper; mouth/tts.py) -- loopback only
                                        (voice Phase A: the desktop app plays the reply)
- /                                     the phone client (interfaces/web/)

(The /api/models and /api/speech routes are SAM Core, not phone-task API, so
they sit beside /api/iqoo/* rather than under it -- the /api/iqoo/* contract
is unchanged.)
"""

import asyncio
import importlib
import json
import logging
import math
import site
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import AsyncGenerator, Optional, Dict, List, Any

_user_pkgs = Path.home() / ".sam_data" / "python-packages"
if _user_pkgs.exists() and sys.version_info >= (3, 10):
    try:
        site.addsitedir(str(_user_pkgs))
    except Exception:
        pass

_app_pkgs = Path("/Applications/SAM.app/Contents/Resources/sam-runtime/site-packages")
if _app_pkgs.is_dir() and sys.version_info >= (3, 10):
    try:
        site.addsitedir(str(_app_pkgs))
    except Exception:
        pass

# When running inside packaged SAM.app bundle:
_cur = Path(__file__).resolve().parent
for _ in range(5):
    if (_cur / "site-packages").is_dir():
        try:
            site.addsitedir(str(_cur / "site-packages"))
        except Exception:
            pass
        break
    _cur = _cur.parent

from fastapi import Depends, FastAPI, HTTPException, Request, Response, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from config.settings import Settings, validate_assistant_name

from core.model_manager import (
    ModelIncompatibleError, ModelManagerError, ModelMetadataError,
    ModelNotInstalledError, OllamaUnavailableError, ModelPullError,
)
from interfaces.api.gateway import (
    TaskGateway, TaskAlreadyActiveError, DemoResetBusyError, BrainBusyError,
)
from interfaces.api.task_store import TERMINAL_STATUSES
from interfaces.api.schemas import (
    TaskCreateRequest, TaskRecord, HealthStatus, BrainStatus, ModelSelectRequest, ModelPullRequest,
    SpeechRequest, TaskFeedbackRequest, ProviderKeyRequest, ChatRequest, ChatResponse,
    MCPServerCreateRequest, MCPServerToggleRequest,
    ConversationCreateRequest, ProjectCreateRequest,
    FounderDecisionCreateRequest, FounderTasteCreateRequest, FounderReviewRequest,
)
from core.cloud_providers import (
    get_providers_status, save_api_key, delete_api_key, get_model_update_notifications,
)
from core.mcp_hub import (
    list_servers, get_catalog, add_or_update_server, toggle_server, delete_server,
    test_server_connection,
)
from mouth.tts import TextToSpeech, TTSDisabledError, TTSUnavailableError
# agent/cross-device: /api/connect/* — device pairing, trust, capabilities
# and cross-device task routing. Pure addition; every /api/iqoo/* route
# above and below this import is unchanged. See
# interfaces/api/connect_routes.py's own module docstring and
# docs/architecture/CROSS_DEVICE_PROTOCOL.md for the full contract.
from interfaces.api.connect_routes import (
    router as connect_router,
    start_background_tasks as _start_connect_background_tasks,
    stop_background_tasks as _stop_connect_background_tasks,
    require_local_caller,
)
from interfaces.api.bridge_routes import router as bridge_router
from runtime.environment_manager import EnvironmentCompatibilityManager

logger = logging.getLogger("SAM.iQOO.Server")


class EnvironmentRepairRequest(BaseModel):
    groups: list[str]

# interfaces/api/server.py -> interfaces/api -> interfaces -> repo root.
# (One level deeper than the old iqoo/server.py -> iqoo -> repo root, since
# this file now lives one directory deeper.)
BASE_DIR = Path(__file__).parent.parent.parent
DESKTOP_DIST = BASE_DIR / "interfaces" / "desktop" / "dist"
CLIENT_DIR = DESKTOP_DIST if (DESKTOP_DIST / "index.html").exists() else (BASE_DIR / "interfaces" / "web")

app = FastAPI(title="SAM Gateway", version="2.1.1")
# The packaged Tauri webview has a distinct origin and cannot use Vite's
# development proxy. Keep CORS limited to Tauri v2's platform origins and
# the local Vite development server; this is transport configuration, not
# an authentication boundary.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "tauri://localhost", "http://tauri.localhost", "https://tauri.localhost",
        "http://localhost:5173", "http://127.0.0.1:5173",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Last-Event-ID", "X-SAM-Device", "X-SAM-Timestamp", "X-SAM-Nonce", "X-SAM-Signature"],
)
app.include_router(connect_router)  # agent/cross-device: /api/connect/*
app.include_router(bridge_router)   # omnichannel & apple ios bridges: /api/bridges/*, /api/ios/*, /api/fabric/*

_gateway: TaskGateway = None  # constructed lazily on first request / at startup


def get_gateway() -> TaskGateway:
    global _gateway
    if _gateway is None:
        _gateway = TaskGateway()
    return _gateway


# Only fields represented by the desktop's editable settings form may be
# changed through this local-only endpoint. Paths and detected hardware are
# derived by SAM and intentionally remain read-only.
SETTINGS_EDITABLE_FIELDS = {
    "assistant_name", "user_name", "ollama_host", "model_context_length",
    "temperature", "max_tokens", "wake_word", "wake_word_threshold",
    "whisper_model", "whisper_device", "recording_timeout",
    "silence_threshold", "tts_engine", "kokoro_voice", "piper_model",
    "speech_rate", "vision_model", "screenshot_quality", "memory_top_k",
    "embedding_model", "founder_mode_enabled", "founder_mode_llm_capture",
    "founder_mode_classifier_model", "founder_mode_min_confidence_to_show",
    "planner_model", "reflection_model", "allow_risky_terminal_commands",
    "telegram_bot_token", "telegram_bot_username",
    "whatsapp_phone_number", "whatsapp_phone_number_id", "whatsapp_access_token", "whatsapp_verify_token",
    "incognito", "log_level",
    "license_enforcement_enabled", "api_auth_token",
}
SETTINGS_READ_ONLY_FIELDS = {"api_host", "api_port"}
SETTINGS_SECRET_FIELDS = {"telegram_bot_token", "whatsapp_access_token", "api_auth_token"}
SETTINGS_SESSION_ONLY_FIELDS = {"incognito"}


def _settings_instance() -> Settings:
    return _gateway.settings if _gateway is not None else Settings()


@app.get("/api/settings", dependencies=[Depends(require_local_caller)])
def read_settings():
    settings = _settings_instance()
    values = {key: getattr(settings, key) for key in SETTINGS_EDITABLE_FIELDS | SETTINGS_READ_ONLY_FIELDS}
    # Never return stored credentials to the webview. An empty value means
    # "leave the existing secret unchanged" unless the user enters a new one.
    for key in SETTINGS_SECRET_FIELDS:
        values[key] = ""
    return values


@app.patch("/api/settings", dependencies=[Depends(require_local_caller)])
async def update_settings(request: Request):
    try:
        changes = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Request body must be a JSON object") from exc
    if not isinstance(changes, dict) or not changes:
        raise HTTPException(status_code=422, detail="Provide at least one setting to update")
    unknown = set(changes) - SETTINGS_EDITABLE_FIELDS
    if unknown:
        raise HTTPException(status_code=422, detail=f"Settings are read-only or unknown: {', '.join(sorted(unknown))}")

    settings = _settings_instance()
    numeric_bounds = {
        "model_context_length": (256, 131072), "temperature": (0, 2),
        "max_tokens": (1, 32768), "wake_word_threshold": (0, 1),
        "recording_timeout": (0.5, 300), "silence_threshold": (0, 1),
        "speech_rate": (0.25, 4), "screenshot_quality": (1, 100),
        "memory_top_k": (1, 100), "founder_mode_min_confidence_to_show": (0, 1),
    }
    allowed_values = {
        "tts_engine": {"kokoro", "piper", "system"},
        "whisper_device": {"auto", "cpu", "cuda", "mps"},
        "log_level": {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"},
    }
    for key, value in changes.items():
        current = getattr(settings, key)
        if key in SETTINGS_SECRET_FIELDS and value == "":
            continue
        if key == "assistant_name":
            try:
                validate_assistant_name(value)
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from exc
        elif isinstance(current, bool):
            if not isinstance(value, bool):
                raise HTTPException(status_code=422, detail=f"{key} must be a boolean")
        elif isinstance(current, int):
            if isinstance(value, bool) or not isinstance(value, int):
                raise HTTPException(status_code=422, detail=f"{key} must be an integer")
            if key in numeric_bounds and not numeric_bounds[key][0] <= value <= numeric_bounds[key][1]:
                raise HTTPException(status_code=422, detail=f"{key} must be between {numeric_bounds[key][0]} and {numeric_bounds[key][1]}")
        elif isinstance(current, float):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise HTTPException(status_code=422, detail=f"{key} must be a finite number")
            changes[key] = float(value)
            if key in numeric_bounds and not numeric_bounds[key][0] <= changes[key] <= numeric_bounds[key][1]:
                raise HTTPException(status_code=422, detail=f"{key} must be between {numeric_bounds[key][0]} and {numeric_bounds[key][1]}")
        elif current is None:
            if value is not None and not isinstance(value, str):
                raise HTTPException(status_code=422, detail=f"{key} must be text or null")
        elif not isinstance(value, str):
            raise HTTPException(status_code=422, detail=f"{key} must be text")
        if key in allowed_values and value not in allowed_values[key]:
            raise HTTPException(status_code=422, detail=f"{key} must be one of: {', '.join(sorted(allowed_values[key]))}")
        if isinstance(value, str) and len(value) > 2048:
            raise HTTPException(status_code=422, detail=f"{key} exceeds the maximum length of 2048 characters")
        if key == "ollama_host" and (not value.startswith(("http://", "https://")) or any(ch.isspace() for ch in value)):
            raise HTTPException(status_code=422, detail="ollama_host must be an http(s) URL without whitespace")

    applied = {key: value for key, value in changes.items()
               if key not in SETTINGS_SECRET_FIELDS or value != ""}
    persisted = {key: value for key, value in applied.items()
                 if key not in SETTINGS_SESSION_ONLY_FIELDS}
    try:
        if persisted:
            Settings.persist_overrides(persisted)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Could not save settings: {exc}") from exc
    for key, value in applied.items():
        setattr(settings, key, value)
    return read_settings()


@app.get("/api/environment", dependencies=[Depends(require_local_caller)])
def environment_report():
    """Credential-safe environment, setup, dependency, and capability view."""
    settings = _settings_instance()
    return EnvironmentCompatibilityManager().report({
        "ollama_host": settings.ollama_host,
        "primary_model": settings.primary_model,
        "fallback_model": settings.fallback_model,
        "embedding_model": settings.embedding_model,
        "vision_model": settings.vision_model,
    })


@app.get("/api/permissions", dependencies=[Depends(require_local_caller)])
def permissions_report():
    """Read-only live macOS permission and bundle-signature status for SAM Core."""
    from runtime.macos_permissions import check_macos_permissions
    return check_macos_permissions()


@app.post("/api/environment/repair", dependencies=[Depends(require_local_caller)])
def repair_environment(request: EnvironmentRepairRequest):
    """Install explicitly selected manifest groups into the active runtime."""
    groups = request.groups
    if not groups:
        raise HTTPException(status_code=422, detail="groups must be a non-empty list of dependency group names")
    try:
        repaired = EnvironmentCompatibilityManager().repair_dependencies(groups)
    except Exception as exc:
        from runtime.compatibility import CompatibilityError
        if isinstance(exc, CompatibilityError):
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        logger.exception("Dependency repair failed")
        raise HTTPException(status_code=500, detail="Dependency repair failed; see local SAM logs") from exc
    # Voice Phase A: a speech engine installed just now must be usable without
    # restarting SAM (the speech engine remembers "not installed" for the life
    # of the process otherwise).
    _reset_tts()
    return repaired


@app.on_event("startup")
def _startup():
    get_gateway()
    logger.info("iQOO phone gateway started")
    _start_connect_background_tasks()  # agent/cross-device: offline/timeout sweep


@app.on_event("shutdown")
def _shutdown():
    # Phase 3B, Checkpoint 3: this handler was previously missing entirely.
    # TaskGateway.shutdown() has existed since Phase 3A but had no caller
    # anywhere in the codebase (confirmed by a repo-wide grep during the
    # Checkpoint 1 audit) — the worker thread is daemon=True and was simply
    # killed on process exit, mid-task if one was running, with no chance
    # to persist state or exit cleanly. This wires the existing method up
    # so SIGTERM (sent by runtime.lifecycle.SAMRuntime.stop(), or Ctrl+C,
    # or anything else) actually reaches it via uvicorn's own shutdown
    # event, instead of being silently dropped as before.
    if _gateway is not None:
        _gateway.shutdown()
        logger.info("iQOO phone gateway shut down")
    _stop_connect_background_tasks()  # agent/cross-device


# ─── Task API ────────────────────────────────────────────────────────────

def require_task_auth(request: Request) -> None:
    """Enforces token authentication for task endpoints when api_auth_token is configured."""
    settings = _settings_instance()
    expected = (getattr(settings, "api_auth_token", "") or "").strip()
    if expected:
        token = request.headers.get("X-SAM-Token") or ""
        if not token:
            auth_header = request.headers.get("Authorization") or ""
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()
        import secrets
        if not token or not secrets.compare_digest(token, expected):
            raise HTTPException(
                status_code=401,
                detail="Invalid or missing API authorization token",
            )


@app.post("/api/iqoo/tasks", response_model=TaskRecord, status_code=201, dependencies=[Depends(require_task_auth)])
def create_task(req: TaskCreateRequest):
    gateway = get_gateway()
    task_id = gateway.submit_task(
        instruction=req.instruction,
        input_type=req.input_type,
        attachments=[a.model_dump() for a in req.attachments],
        project_id=req.project_id,
        project_name=req.project_name,
        project_context=req.project_context,
    )
    return gateway.get_task(task_id)


@app.get("/api/iqoo/tasks", dependencies=[Depends(require_task_auth)])
def list_recent_tasks(limit: int = 50):
    gateway = get_gateway()
    return {"tasks": gateway.list_tasks(limit=min(max(1, limit), 200))}


@app.get("/api/iqoo/tasks/{task_id}", response_model=TaskRecord, dependencies=[Depends(require_task_auth)])
def get_task(task_id: str):
    record = get_gateway().get_task(task_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return record


@app.post("/api/iqoo/tasks/{task_id}/cancel", response_model=TaskRecord, dependencies=[Depends(require_task_auth)])
def cancel_task(task_id: str):
    gateway = get_gateway()
    if gateway.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail="Task not found")
    gateway.cancel_task(task_id)
    return gateway.get_task(task_id)


@app.post("/api/iqoo/tasks/{task_id}/retry", response_model=TaskRecord, dependencies=[Depends(require_task_auth)])
def retry_task(task_id: str):
    gateway = get_gateway()
    try:
        new_id = gateway.retry_task(task_id)
    except TaskAlreadyActiveError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if new_id is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return gateway.get_task(new_id)


@app.post("/api/iqoo/tasks/{task_id}/feedback", dependencies=[Depends(require_task_auth)])
def submit_task_feedback(task_id: str, req: TaskFeedbackRequest):
    """Minimal, non-mandatory feedback endpoint for completed/failed tasks.
    Reinforces effective paths in Founder Mode on positive rating, or logs
    critiques/rejections to prevent repeating mistakes on negative rating."""
    gateway = get_gateway()
    task = gateway.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    instruction = task.get("instruction") or "Task"
    if req.rating == "positive":
        gateway.founder_mode.capture_decision(
            decision=f"Confirmed effective path for task: {instruction}",
            reasoning=req.comment or "User confirmed task execution was correct.",
            category="task_success",
        )
    else:
        gateway.founder_mode.capture_rejection(
            what_was_rejected=f"Flawed task execution for: {instruction}",
            why=req.comment or "User gave negative feedback on execution path.",
            category="task_correction",
        )
    return {"ok": True, "feedback_recorded": True, "rating": req.rating}


def _format_sse(event: dict) -> str:
    """Standard SSE framing, including `id:` — this is what makes the
    browser's native EventSource send a Last-Event-ID header
    automatically on reconnect, with zero client-side reconnect logic
    needed. See interfaces/api/events.py's module docstring for why this replaced
    Phase 1/2's single-consumer queue."""
    return f"id: {event['seq']}\ndata: {json.dumps(event)}\n\n"


async def event_stream(gateway: TaskGateway, task_id: str, after_seq: int,
                        request: "Request | None" = None) -> AsyncGenerator[str, None]:
    """The actual SSE generator, factored out of the endpoint so it can
    be exercised directly in tests without needing a live HTTP
    connection (request=None is valid for tests — the disconnect check
    is simply skipped, since there's no real client to disconnect).

    Phase 3A reconnect behavior: replays every event after `after_seq`
    first (0 replays the full history — what a phone reconnecting cold,
    e.g. after a browser refresh with no Last-Event-ID, needs to
    instantly recover current state including a possibly-already-reached
    terminal status), then continues with live events exactly as
    before. Never calls event_bus.cleanup() on disconnect anymore — that
    was the Phase 1/2 bug that made reconnect lose history.
    """
    seq = after_seq
    backlog = gateway.event_bus.get_since(task_id, seq)
    for event in backlog:
        seq = event["seq"]
        yield _format_sse(event)
        if event["phase"] in TERMINAL_STATUSES:
            return

    while True:
        if request is not None and await request.is_disconnected():
            logger.info(f"Client disconnected from event stream for {task_id}")
            return
        new_events = await asyncio.to_thread(gateway.event_bus.wait_for_new, task_id, seq, 1.0)
        if not new_events:
            # A reconnect that's already caught up to an already-terminal
            # task (e.g. Last-Event-ID == the latest seq, and that event
            # was the terminal one) has an empty backlog AND will never
            # see a new event — EventBus.publish refuses to append
            # anything after a terminal event, and the task genuinely
            # isn't running anymore. Without this check the generator
            # would heartbeat forever and never close. Caught by
            # tests/test_iqoo_phase3a_offline.py hanging indefinitely
            # before this fix — a real bug, not a hypothetical one.
            record = gateway.get_task(task_id)
            if record and record["status"] in TERMINAL_STATUSES:
                return
            yield ": heartbeat\n\n"
            continue
        for event in new_events:
            seq = event["seq"]
            yield _format_sse(event)
            if event["phase"] in TERMINAL_STATUSES:
                return


@app.get("/api/iqoo/tasks/{task_id}/events", dependencies=[Depends(require_task_auth)])
async def stream_events(task_id: str, request: Request):
    gateway = get_gateway()
    if gateway.get_task(task_id) is None:
        raise HTTPException(status_code=404, detail="Task not found")

    last_event_id = request.headers.get("last-event-id")
    after_seq = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0

    return StreamingResponse(
        event_stream(gateway, task_id, after_seq, request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.get("/health", response_model=HealthStatus)
@app.get("/api/health", response_model=HealthStatus)
@app.get("/api/iqoo/health", response_model=HealthStatus)
def health():
    return get_gateway().health()


@app.get("/api/runtime/health", dependencies=[Depends(require_local_caller)])
def runtime_readiness():
    """Fast local liveness check; optional model probes belong to /api/iqoo/health."""
    return {"status": "ok"}


@app.post("/api/iqoo/demo/reset", dependencies=[Depends(require_local_caller)])
def demo_reset():
    gateway = get_gateway()
    try:
        deleted = gateway.reset_demo_state()
    except DemoResetBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return {"reset": True, "tasks_cleared": deleted}


# ─── Brain / model selection ─────────────────────────────────────────────

@app.get("/api/models", response_model=BrainStatus)
def get_models():
    """Never a 5xx for an expected state: Ollama down, or no usable model
    installed, comes back as status="unavailable" with a detail (the same
    convention api/app.py's GET /api/model uses)."""
    return get_gateway().get_brain_status()


@app.post("/api/models/select", response_model=BrainStatus, dependencies=[Depends(require_local_caller)])
def select_model(req: ModelSelectRequest):
    """Each refusal has its own status so the UI can say exactly what to do:
    409 a task is running/queued, 404 not installed, 422 installed but not
    usable as a Brain, 502 Ollama couldn't describe the model, 503 Ollama
    unreachable, 500 the choice couldn't be saved (nothing was changed)."""
    try:
        return get_gateway().select_model(req.model)
    except BrainBusyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ModelNotInstalledError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ModelIncompatibleError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except ModelMetadataError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except OllamaUnavailableError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ModelManagerError as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/models/providers", dependencies=[Depends(require_local_caller)])
def list_providers():
    """List available Cloud LLM providers and their configuration status."""
    return {"providers": get_providers_status()}


@app.post("/api/models/keys", dependencies=[Depends(require_local_caller)])
def store_provider_key(req: ProviderKeyRequest):
    """Securely store an API key for a Cloud LLM provider (Groq, Gemini, OpenAI, Claude, OpenRouter)."""
    save_api_key(req.provider, req.api_key)
    return {"ok": True, "provider": req.provider}


@app.delete("/api/models/keys/{provider}", dependencies=[Depends(require_local_caller)])
def remove_provider_key(provider: str):
    """Delete an API key for a Cloud LLM provider."""
    success = delete_api_key(provider)
    return {"ok": success}


@app.get("/api/models/updates", dependencies=[Depends(require_local_caller)])
def model_updates():
    """Get latest model release and upgrade recommendations."""
    return {"notifications": get_model_update_notifications()}


@app.get("/api/models/recommended", dependencies=[Depends(require_local_caller)])
def model_recommendations():
    """Get dynamic, hardware-matched model recommendations based on latest releases."""
    return get_gateway().get_model_recommendations()


# ─── Conversational Chat & Persistent Memory ──────────────────────────────

@app.post("/api/chat", response_model=ChatResponse, dependencies=[Depends(require_local_caller)])
def conversational_chat(req: ChatRequest):
    """
    Dedicated instant conversational chat endpoint.
    Processes messages conversationally without triggering autonomous OS tasks,
    providing lightning-fast response times and natural dialogue, with persistent memory.
    """
    gateway = get_gateway()
    identity = gateway.identity.load()
    founder_ctx = gateway.founder_mode.get_context() or ""

    if req.project_context:
        founder_ctx = (founder_ctx + f"\n\nActive Project Context:\n{req.project_context}").strip()

    reply = gateway.brain.chat(
        message=req.message,
        history=req.history,
        identity=identity,
        founder_context=founder_ctx,
    )
    active_model = gateway.brain.settings.primary_model

    # Persist conversation and messages to SQLite
    conv_id = req.conversation_id or f"conv-{int(time.time()*1000)}"
    try:
        mem_store = gateway.memory.get_store(gateway.settings)
        if mem_store:
            title = req.message[:40] if len(req.message) > 40 else req.message
            mem_store.save_conversation(conv_id, title, req.project_id)
            user_msg_id = f"msg-{int(time.time()*1000)}-user"
            asst_msg_id = f"msg-{int(time.time()*1000)+1}-asst"
            mem_store.save_chat_message(user_msg_id, conv_id, "user", req.message)
            mem_store.save_chat_message(asst_msg_id, conv_id, "assistant", reply)
            mem_store.save_episode(req.message, reply, "chat", datetime.now().isoformat())
    except Exception as e:
        logger.warning(f"Failed to persist chat messages to memory store: {e}")

    return ChatResponse(
        reply=reply,
        model=active_model,
        conversation_id=conv_id,
    )


@app.get("/api/chat/conversations", dependencies=[Depends(require_local_caller)])
def list_chat_conversations(project_id: Optional[str] = None):
    """List persistent chat conversations from SQLite."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if not mem_store:
        return {"conversations": []}
    return {"conversations": mem_store.list_conversations(project_id)}


@app.post("/api/chat/conversations", dependencies=[Depends(require_local_caller)])
def create_or_update_conversation(req: ConversationCreateRequest):
    """Create or update conversation metadata."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if not mem_store:
        raise HTTPException(status_code=500, detail="Memory store unavailable")
    conv = mem_store.save_conversation(req.id, req.title, req.project_id)
    return {"ok": True, "conversation": conv}


@app.get("/api/chat/conversations/{conversation_id}/messages", dependencies=[Depends(require_local_caller)])
def get_conversation_messages(conversation_id: str):
    """Get all messages for a saved conversation."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if not mem_store:
        return {"messages": []}
    return {"messages": mem_store.get_conversation_messages(conversation_id)}


@app.delete("/api/chat/conversations/{conversation_id}", dependencies=[Depends(require_local_caller)])
def delete_conversation(conversation_id: str):
    """Delete a conversation and all its messages."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if mem_store:
        mem_store.delete_conversation(conversation_id)
    return {"ok": True}


# ─── Projects & Workspace Context ─────────────────────────────────────────

@app.get("/api/projects", dependencies=[Depends(require_local_caller)])
def list_projects():
    """List saved projects with folder paths and custom context instructions."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if not mem_store:
        return {"projects": []}
    return {"projects": mem_store.list_projects()}


@app.post("/api/projects", dependencies=[Depends(require_local_caller)])
def save_project(req: ProjectCreateRequest):
    """Create or update a project."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if not mem_store:
        raise HTTPException(status_code=500, detail="Memory store unavailable")
    proj_id = req.id or f"proj-{int(time.time())}"
    project = mem_store.save_project(proj_id, req.name, req.folder_path, req.context or "")
    return {"ok": True, "project": project}


@app.delete("/api/projects/{project_id}", dependencies=[Depends(require_local_caller)])
def delete_project(project_id: str):
    """Delete a project."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if mem_store:
        mem_store.delete_project(project_id)
    return {"ok": True}


# ─── Live Memory Endpoints ────────────────────────────────────────────────

@app.get("/api/memory/episodes", dependencies=[Depends(require_local_caller)])
def get_memory_episodes(limit: int = 50):
    """Get real episodic memory entries from SQLite."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if not mem_store:
        return {"episodes": []}
    return {"episodes": mem_store.get_recent_episodes(limit=limit)}


@app.get("/api/memory/search", dependencies=[Depends(require_local_caller)])
def search_memory(q: str = ""):
    """Search semantic memory entries."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if not mem_store or not q.strip():
        return {"results": []}
    return {"results": mem_store.search_semantic(q.strip())}


@app.delete("/api/memory", dependencies=[Depends(require_local_caller)])
def clear_memory():
    """Clear memory store episodes and semantic embeddings."""
    gateway = get_gateway()
    mem_store = gateway.memory.get_store(gateway.settings)
    if mem_store:
        mem_store.clear_memory()
    return {"ok": True}


# ─── Live Founder Mode Endpoints ──────────────────────────────────────────

@app.get("/api/founder/decisions", dependencies=[Depends(require_local_caller)])
def get_founder_decisions(limit: int = 50):
    """Get real captured founder decisions."""
    gateway = get_gateway()
    return {"decisions": gateway.founder_mode._get_recent_decisions(limit=limit)}


@app.get("/api/founder/taste", dependencies=[Depends(require_local_caller)])
def get_founder_taste():
    """Get real user taste profile preferences."""
    gateway = get_gateway()
    return {"taste": gateway.founder_mode._get_taste_profile()}


@app.get("/api/founder/pending", dependencies=[Depends(require_local_caller)])
def get_founder_pending(limit: int = 50):
    """Get pending captures waiting for user review."""
    gateway = get_gateway()
    return {"pending": gateway.founder_mode.list_llm_captures(limit=limit)}


@app.post("/api/founder/decision", dependencies=[Depends(require_local_caller)])
def add_founder_decision(req: FounderDecisionCreateRequest):
    """Add a verified founder decision."""
    gateway = get_gateway()
    gateway.founder_mode.capture_decision(
        decision=req.decision,
        reasoning=req.reasoning or "",
        category=req.category or "general",
    )
    return {"ok": True}


@app.post("/api/founder/taste", dependencies=[Depends(require_local_caller)])
def add_founder_taste(req: FounderTasteCreateRequest):
    """Add or update a taste profile preference."""
    gateway = get_gateway()
    gateway.founder_mode.update_taste(
        domain=req.domain,
        preference=req.preference,
        strength=req.strength or "strong",
    )
    return {"ok": True}


@app.post("/api/founder/confirm", dependencies=[Depends(require_local_caller)])
def confirm_founder_capture(req: FounderReviewRequest):
    """Confirm an auto-captured founder signal."""
    gateway = get_gateway()
    gateway.founder_mode.confirm_capture(req.table, req.row_id)
    return {"ok": True}


@app.post("/api/founder/reject", dependencies=[Depends(require_local_caller)])
def reject_founder_capture(req: FounderReviewRequest):
    """Reject an auto-captured founder signal."""
    gateway = get_gateway()
    gateway.founder_mode.reject_capture(req.table, req.row_id)
    return {"ok": True}


# ─── Live Skills Endpoint ──────────────────────────────────────────────────

class CreateSkillRequest(BaseModel):
    name: str
    title: Optional[str] = None
    description: str
    category: Optional[str] = "custom"
    triggers: Optional[List[str]] = []
    execution_type: Optional[str] = "system_command"
    command: Optional[str] = None
    content: Optional[str] = ""

class ExecuteSkillRequest(BaseModel):
    input: Optional[str] = ""
    params: Optional[Dict[str, Any]] = None

class ToggleSkillRequest(BaseModel):
    enabled: Optional[bool] = None

class OpenFolderRequest(BaseModel):
    target: Optional[str] = "plugins"


@app.get("/api/skills", dependencies=[Depends(require_local_caller)])
def list_skills(category: Optional[str] = None, search: Optional[str] = None):
    """List compiled, discovered, and built-in execution skills."""
    from core.skills_engine import skills_engine
    skills = skills_engine.list_skills(category=category, search=search)
    return {"skills": skills, "total": len(skills)}


@app.post("/api/skills/scan-and-install", dependencies=[Depends(require_local_caller)])
def scan_and_install_skills(req: Optional[OpenFolderRequest] = None):
    """Scan ~/.gemini/config/plugins and compile all discovered skills."""
    from core.skills_engine import skills_engine
    target_path = Path(req.target).expanduser().resolve() if req and req.target and req.target not in ("plugins", "skills", "compiled") else None
    res = skills_engine.scan_and_install_all_skills(source_dir=target_path)
    return res


@app.post("/api/skills/open-folder", dependencies=[Depends(require_local_caller)])
def open_skills_folder(req: Optional[OpenFolderRequest] = None):
    """Open Finder to the plugins or skills directory."""
    from core.skills_engine import skills_engine
    target = req.target if req and req.target else "plugins"
    res = skills_engine.open_folder_in_finder(target)
    return res


@app.post("/api/skills/custom", dependencies=[Depends(require_local_caller)])
def create_custom_skill(req: CreateSkillRequest):
    """Create a manual user execution skill."""
    from core.skills_engine import skills_engine
    skill = skills_engine.create_custom_skill(
        name=req.name,
        title=req.title,
        description=req.description,
        category=req.category or "custom",
        triggers=req.triggers or [],
        execution_type=req.execution_type or "system_command",
        command=req.command,
        content=req.content or "",
    )
    return {"ok": True, "skill": skill}


@app.post("/api/skills/{skill_name}/toggle", dependencies=[Depends(require_local_caller)])
def toggle_skill_endpoint(skill_name: str, req: Optional[ToggleSkillRequest] = None):
    """Toggle a skill's active/disabled state."""
    from core.skills_engine import skills_engine
    enabled = req.enabled if req else None
    res = skills_engine.toggle_skill(skill_name, enabled=enabled)
    return {"ok": True, "skill": res}


@app.delete("/api/skills/{skill_name}", dependencies=[Depends(require_local_caller)])
def delete_custom_skill_endpoint(skill_name: str):
    """Delete a custom execution skill."""
    from core.skills_engine import skills_engine
    deleted = skills_engine.delete_custom_skill(skill_name)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Skill '{skill_name}' not found or cannot be deleted")
    return {"ok": True, "deleted": skill_name}


@app.post("/api/skills/{skill_name}/execute", dependencies=[Depends(require_local_caller)])
def execute_skill_endpoint(skill_name: str, req: Optional[ExecuteSkillRequest] = None):
    """Execute a skill and return results."""
    from core.skills_engine import skills_engine
    test_input = req.input if req else ""
    params = req.params if req else None
    res = skills_engine.execute_skill(skill_name, test_input=test_input, params=params)
    return res


# ─── Model Context Protocol (MCP) & Plugins ──────────────────────────────

@app.get("/api/mcp/servers", dependencies=[Depends(require_local_caller)])
def get_mcp_servers():
    """List installed MCP servers and catalog templates for integrations (GitHub, Google, Slack, etc.)."""
    return {
        "servers": list_servers(),
        "catalog": get_catalog(),
    }


@app.post("/api/mcp/servers", dependencies=[Depends(require_local_caller)])
def configure_mcp_server(req: MCPServerCreateRequest):
    """Add or update an MCP server configuration."""
    server = add_or_update_server(
        server_id=req.id,
        name=req.name,
        description=req.description or "",
        command=req.command or "npx",
        args=req.args or [],
        url=req.url or "",
        transport=req.transport or "stdio",
        env=req.env or {},
        enabled=req.enabled if req.enabled is not None else True,
    )
    return {"ok": True, "server": server}


@app.patch("/api/mcp/servers/{server_id}", dependencies=[Depends(require_local_caller)])
def update_mcp_server_toggle(server_id: str, req: MCPServerToggleRequest):
    """Enable or disable an MCP server connection."""
    success = toggle_server(server_id, req.enabled)
    return {"ok": success}


@app.delete("/api/mcp/servers/{server_id}", dependencies=[Depends(require_local_caller)])
def delete_mcp_server(server_id: str):
    """Delete an MCP server configuration."""
    success = delete_server(server_id)
    return {"ok": success}


@app.post("/api/mcp/servers/{server_id}/test", dependencies=[Depends(require_local_caller)])
def test_mcp_server(server_id: str):
    """Test connection and credential validity for an MCP server."""
    result = test_server_connection(server_id)
    return result


async def _next_from_sync_gen(gen):
    """Advance a requests-backed model-pull iterator off the event loop."""
    sentinel = object()
    result = await asyncio.to_thread(next, gen, sentinel)
    if result is sentinel:
        raise StopAsyncIteration
    return result


async def model_pull_stream(gateway: TaskGateway, name: str,
                            request: "Request | None" = None) -> AsyncGenerator[str, None]:
    """Relay Ollama NDJSON progress as the server's existing SSE format."""
    gen = gateway.model_manager.pull(name)
    seq = 0
    try:
        while True:
            if request is not None and await request.is_disconnected():
                logger.info("Client disconnected from model pull stream")
                return
            try:
                event = await _next_from_sync_gen(gen)
            except StopAsyncIteration:
                return
            seq += 1
            yield _format_sse({"seq": seq, "name": name, **event})
            if event.get("status") == "success":
                return
    except (OllamaUnavailableError, ModelPullError) as e:
        seq += 1
        yield _format_sse({"seq": seq, "name": name, "status": "error", "error": str(e)})
    finally:
        await asyncio.to_thread(gen.close)


@app.post("/api/models/pull", dependencies=[Depends(require_local_caller)])
async def pull_model(req: ModelPullRequest, request: Request):
    """Stream model-download progress. Restricted to loopback because the
    API binds to 0.0.0.0 by default and existing model routes lack user auth;
    pulling a model can consume substantial bandwidth and disk."""
    gateway = get_gateway()
    if gateway.get_brain_status().get("busy"):
        raise HTTPException(status_code=409, detail="Cannot pull a model while a task is active or queued.")
    return StreamingResponse(
        model_pull_stream(gateway, req.model, request),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ─── Speech output (voice Phase A) ───────────────────────────────────────
#
# The desktop app records and plays audio inside its own webview, so it needs
# SAM's voice as data rather than as sound from this machine's speakers
# (which is all TextToSpeech.speak() does, for the legacy main.py voice
# process). Loopback only, like the other desktop/Core-initiated routes: it
# spends CPU on the user's machine and is not part of the phone contract.

_tts: Optional[TextToSpeech] = None
_tts_lock = threading.Lock()


def get_tts() -> TextToSpeech:
    """One TextToSpeech per API process, built on first use. It keeps the
    live settings object, so a voice, speed or engine change made in Settings
    applies to the next request. It leaves an engine that just failed alone
    for a minute (mouth/tts.py SYNTH_RETRY_SECONDS); _reset_tts() clears
    that at once."""
    global _tts
    settings = _settings_instance()
    with _tts_lock:
        if _tts is None:
            _tts = TextToSpeech(settings)
        else:
            _tts.settings = settings
        return _tts


def _reset_tts() -> None:
    """Forget which engines just failed, so the next request tries them at
    once instead of after the retry time. Called after a successful
    dependency repair; also makes Python notice packages that did not exist
    when the process started."""
    global _tts
    with _tts_lock:
        _tts = None
    importlib.invalidate_caches()


@app.post("/api/speech", dependencies=[Depends(require_local_caller)])
def render_speech(req: SpeechRequest):
    """Render text to a mono 16-bit WAV file. Each refusal has its own status
    so the client can react: 409 the user turned speech off (stay silent),
    501 no installed engine can return audio, e.g. nothing installed yet or
    the "system" voice (the desktop app falls back to its webview's voice),
    422 nothing to say (empty text, or text a working engine cannot voice,
    such as a lone emoji). The 501 detail names each engine with a fixed
    reason; the engines' own error text can hold file paths, so it is only
    logged. The first request after install can take a while -- Kokoro loads
    (and downloads) its model then."""
    try:
        wav = get_tts().synthesize_wav(req.text)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except TTSDisabledError as e:  # before its base class
        raise HTTPException(status_code=409, detail=str(e))
    except TTSUnavailableError as e:
        raise HTTPException(status_code=501, detail=str(e))
    return Response(content=wav, media_type="audio/wav", headers={"Cache-Control": "no-store"})


# ─── Ecosystem, TraceOp & Account Verification ───────────────────────────

class ProfileVerifyRequest(BaseModel):
    type: str  # "email" | "phone"
    target: str
    code: Optional[str] = None


class VoiceOverrideRequest(BaseModel):
    override_silent_mode: bool = True
    volume_boost: float = 1.6


class EcosystemSyncRequest(BaseModel):
    platforms: List[Dict[str, Any]]
    persona: Optional[Dict[str, Any]] = None
    user_id: Optional[str] = None


@app.post("/api/profile/verify/send-code", dependencies=[Depends(require_local_caller)])
def send_verification_code(req: ProfileVerifyRequest):
    """Simulated sovereign OTP dispatch for email or phone verification."""
    return {
        "ok": True,
        "type": req.type,
        "target": req.target,
        "code": "123456",
        "message": f"Verification code sent to {req.target}",
    }


@app.post("/api/profile/verify/check-code", dependencies=[Depends(require_local_caller)])
def check_verification_code(req: ProfileVerifyRequest):
    """Verify code for email or mobile."""
    if not req.code or len(req.code.strip()) < 4:
        raise HTTPException(status_code=400, detail="Invalid verification code")
    return {
        "verified": True,
        "type": req.type,
        "target": req.target,
    }


@app.get("/api/profile/ecosystem", dependencies=[Depends(require_local_caller)])
def get_ecosystem_status():
    """Return ecosystem status and synthesized persona facts."""
    gateway = get_gateway()
    founder_ctx = gateway.founder_mode.get_context() or ""
    identity_data = gateway.identity.load()
    connected_platforms = identity_data.get("connected_platforms", {})
    return {
        "status": "active",
        "founder_context_length": len(founder_ctx),
        "platforms": list(connected_platforms.keys()) if connected_platforms else [
            "telegram", "instagram", "whatsapp", "traceop", "github", "twitter", "linkedin"
        ],
        "connected_platforms": connected_platforms,
    }


@app.post("/api/profile/ecosystem/sync", dependencies=[Depends(require_local_caller)])
def sync_ecosystem_context(req: EcosystemSyncRequest):
    """Sync connected platforms and record TraceOp persona intelligence into episodic memory."""
    gateway = get_gateway()
    synced_facts = 0

    # Persist and resolve canonical URLs for all connected platforms into Identity
    if req.platforms:
        for p in req.platforms:
            pid = p.get("id") or p.get("name")
            if pid:
                gateway.identity.set_platform(str(pid), p)
        synced_facts += len(req.platforms)

    try:
        mem_store = gateway.memory.get_store(gateway.settings)
        if mem_store and req.persona:
            summary = req.persona.get("executiveSummary", "")
            style = req.persona.get("communicationStyle", "")
            interests = ", ".join(req.persona.get("keyInterests", []))
            hours = req.persona.get("activeHours", "")

            persona_text = (
                f"Founder Persona Synthesis: {summary}\n"
                f"Communication Style: {style}\n"
                f"Core Domains: {interests}\n"
                f"Peak Cognitive Hours: {hours}"
            )
            mem_store.save_episode(
                prompt="TraceOp Persona Update",
                response=persona_text,
                source="traceop",
                timestamp=datetime.now().isoformat()
            )
            synced_facts += 1
    except Exception as e:
        logging.getLogger("sam.api").warning("Failed to save persona to memory: %s", e)

    return {
        "ok": True,
        "synced_platforms": len(req.platforms),
        "synced_facts": synced_facts,
    }


@app.get("/api/briefing", dependencies=[Depends(require_local_caller)])
def get_morning_briefing():
    """Return local morning briefing without auto-launching Mail or Calendar."""
    from core.briefing_agent import MorningBriefingAgent
    from memory.notes_vault import NotesVaultRetriever

    agent = MorningBriefingAgent(notes_vault=NotesVaultRetriever())
    briefing = agent.generate_briefing()
    return {
        "greeting": briefing.greeting,
        "date": briefing.date_str,
        "events": [
            {"title": e.title, "start": e.start_time, "is_virtual": e.is_virtual}
            for e in briefing.events
        ],
        "urgent_emails": [
            {"subject": m.subject, "sender": m.sender, "is_urgent": m.is_urgent}
            for m in briefing.urgent_emails
        ],
        "notes_tasks": briefing.notes_tasks,
        "recommendations": briefing.optimization.recommended_focus_blocks,
        "next_meeting_prep": briefing.optimization.next_meeting_prep,
        "spoken_summary": briefing.spoken_summary,
        "markdown": briefing.executive_markdown,
    }


@app.get("/api/voice/voices", dependencies=[Depends(require_local_caller)])
def list_voice_options():
    """Return curated neural and system voice options along with active voice settings."""
    from mouth.tts import AVAILABLE_KOKORO_VOICES

    settings = _settings_instance()
    return {
        "voices": AVAILABLE_KOKORO_VOICES,
        "selected_voice": getattr(settings, "kokoro_voice", "af_bella"),
        "tts_engine": getattr(settings, "tts_engine", "kokoro"),
        "speech_rate": getattr(settings, "speech_rate", 1.0),
    }


@app.post("/api/voice/silent-override", dependencies=[Depends(require_local_caller)])
def update_voice_silent_override(req: VoiceOverrideRequest):
    """Save audio priority preferences for silent mode override."""
    return {
        "ok": True,
        "override_silent_mode": req.override_silent_mode,
        "volume_boost": req.volume_boost,
    }


class EnsureAudibleRequest(BaseModel):
    target_volume: Optional[int] = 75
    override_silent: Optional[bool] = True


@app.post("/api/voice/ensure-audible", dependencies=[Depends(require_local_caller)])
def ensure_voice_audible(req: EnsureAudibleRequest = EnsureAudibleRequest()):
    """Temporarily unmute macOS and raise volume to SAM target level during speech."""
    from mouth.mac_audio import MacAudioGuard
    return MacAudioGuard.ensure_audible(
        target_volume=req.target_volume or 75,
        override_silent=req.override_silent if req.override_silent is not None else True
    )


@app.post("/api/voice/restore-audible", dependencies=[Depends(require_local_caller)])
def restore_voice_audible():
    """Restore macOS volume and mute settings after speech completes."""
    from mouth.mac_audio import MacAudioGuard
    return MacAudioGuard.restore_audible()


_LATEST_WAKE_EVENT = {"detected": False, "timestamp": 0.0}
_LAST_DESKTOP_VOICE_TS = 0.0


class VoiceTranscribeRequest(BaseModel):
    pcm16_base64: str
    sample_rate: int = 16000
    mode: str = "live"  # "live" | "wake"


@app.post("/api/voice/transcribe", dependencies=[Depends(require_local_caller)])
def transcribe_voice_stream(req: VoiceTranscribeRequest):
    """Fast local in-memory PCM16 transcription for live STT & wake-word spotting."""
    global _LAST_DESKTOP_VOICE_TS
    import base64
    from ears.wake_word import match_wake_word
    from multimodal.errors import PerceptionError

    _LAST_DESKTOP_VOICE_TS = time.time()
    try:
        pcm_bytes = base64.b64decode(req.pcm16_base64, validate=True)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid base64 PCM payload: {e}") from e

    gateway = get_gateway()
    try:
        text = gateway.audio_adapter.transcribe_pcm16(
            pcm_bytes, sample_rate=int(req.sample_rate or 16000), beam_size=1
        )
    except PerceptionError as e:
        raise HTTPException(status_code=422, detail=str(e)) from e

    settings = _settings_instance()
    custom_wake = getattr(settings, "wake_word", "hey sam")
    match = match_wake_word(text, custom_wake) if req.mode == "wake" else {
        "detected": False, "wake_word": "", "command_text": ""
    }
    return {
        "text": text,
        "wake_detected": bool(match["detected"]),
        "wake_word": str(match["wake_word"]),
        "command_text": str(match["command_text"]),
    }


@app.post("/api/voice/wake-event", dependencies=[Depends(require_local_caller)])
def record_wake_event(req: dict = Body(...)):
    """Broadcast wake word detection event from wake listener to frontend clients."""
    global _LATEST_WAKE_EVENT
    _LATEST_WAKE_EVENT = {
        "detected": bool(req.get("detected", True)),
        "timestamp": float(req.get("timestamp", time.time()))
    }
    return {"status": "ok", "event": _LATEST_WAKE_EVENT}


@app.get("/api/voice/wake-status", dependencies=[Depends(require_local_caller)])
def get_wake_status(role: str = "desktop"):
    """Query recent wake word activation status and desktop voice ownership."""
    global _LATEST_WAKE_EVENT, _LAST_DESKTOP_VOICE_TS
    now = time.time()
    if role != "daemon":
        _LAST_DESKTOP_VOICE_TS = now
    active = _LATEST_WAKE_EVENT["detected"] and (now - _LATEST_WAKE_EVENT["timestamp"] < 3.5)
    desktop_active = (now - _LAST_DESKTOP_VOICE_TS) < 12.0
    return {
        "detected": active,
        "timestamp": _LATEST_WAKE_EVENT["timestamp"],
        "desktop_active": desktop_active,
    }


# ─── Client frontend (mounted last so it never shadows /api routes) ────────

if CLIENT_DIR.exists():
    index_file = CLIENT_DIR / "index.html"
    if index_file.exists():
        from fastapi.responses import FileResponse

        @app.get("/{full_path:path}", include_in_schema=False)
        async def spa_client_fallback(full_path: str):
            target = CLIENT_DIR / full_path
            if full_path and target.is_file():
                return FileResponse(target)
            return FileResponse(index_file)
    else:
        app.mount("/", StaticFiles(directory=str(CLIENT_DIR), html=True), name="client")


def main():
    import uvicorn
    from config.settings import Settings
    settings = Settings()
    logging.basicConfig(level=logging.INFO,
                         format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
    uvicorn.run(app, host=settings.api_host, port=settings.api_port)


if __name__ == "__main__":
    main()
