"""
SAM Interfaces — API — Task Gateway (Phase 1 + Phase 2 + Phase 3A reliability)

(Moved here in Phase 3A.5 — originated as iqoo/gateway.py. This is the
phone-task HTTP interface's own implementation, not a component other
interfaces call into — Telegram has its own separate construction of
the same Core stack, same as before. iqoo/gateway.py now forwards here
for backward compatibility.)

Thin adapter between the phone-facing HTTP API and SAM's existing
orchestration. Does NOT reimplement Brain, Planner, ReAct, Memory, or
Verification — it constructs the same objects the same way
ecosystem/telegram_bridge.py already does (a fully separate instance
set, not shared with main.py's voice/text process) and calls the exact
same entry points main.py calls: brain.process() then
react_loop.run_planned_task().

Phase 2 adds one step before that: for image/voice tasks, _perceive()
(below) turns the phone's attachments into plain text context via
VisionAdapter/AudioAdapter, then hands that text to the exact same
Brain/Planner/ReAct path a typed task already used in Phase 1. The
Brain never sees an image or audio byte — only text, exactly as before.

Phase 3A adds reliability around all of that without touching any of
it: a hard per-task timeout watchdog, startup recovery for tasks
orphaned by a server restart, retry validation, an explicit demo reset,
and richer health diagnostics. See docs/iqoo/ARCHITECTURE.md's Phase 3A
section for the timeout design's honest trade-off (it cannot forcibly
kill a stuck synchronous Hands call — nothing in Python can, short of
killing the process — so it reports failure to the phone immediately
but the worker still waits for the orphaned thread to actually finish
before touching Hands again, to preserve the single-flight invariant
below).

Concurrency: SAM's Hands (browser, vision, terminal) are not built for
concurrent execution — this is a standing invariant already enforced by
main.py's _process_lock and telegram_bridge's asyncio.Lock. This gateway
holds the same invariant with one dedicated worker thread processing a
FIFO queue of task_ids, so tasks submitted from the phone can never race
against each other or corrupt shared state (satisfies PDR 8.7's
"Repeated requests do not corrupt task state"). Perception (Phase 2)
runs on this same single worker thread, so it is serialized exactly like
everything else — no separate perception concurrency model was added.
"""

import logging
import queue
import threading
import time
from dataclasses import replace
from typing import Optional

from interfaces.api.task_store import TaskStore, TERMINAL_STATUSES
from interfaces.api.events import EventBus
from multimodal.errors import PerceptionError, PerceptionCancelled

# Phase 2 (task lifecycle): run_planned_task()/run_task() now report an honest
# TaskOutcome.status (success/failed/stopped_after_retries/unable_to_verify/
# cancelled — see agent/react_loop.py). Both the frontend's IqooPhase/
# TERMINAL_PHASES union (interfaces/desktop/src/api/types.ts) and this
# backend's own task_store.TERMINAL_STATUSES are a closed
# completed/failed/cancelled vocabulary, so the finer distinction is mapped
# onto it here rather than passed through raw — an unrecognized status would
# not trip task_store's "once terminal, stays terminal" guard (it isn't in
# TERMINAL_STATUSES), and the frontend would not treat it as done either,
# leaving the task looking stuck rather than showing a clear failure.
# outcome.status and the result text itself still carry the fuller
# distinction for anything else (logs, reflection, main.py, Telegram).
_OUTCOME_TO_GATEWAY_STATUS = {"success": "completed", "completed": "completed", "cancelled": "cancelled"}
from multimodal.vision.adapter import VisionAdapter
from multimodal.audio.adapter import AudioAdapter

logger = logging.getLogger("SAM.iQOO.Gateway")

# Phase 3A: hard ceiling on a single task's total processing time
# (perception + understanding + planning + execution + verification
# combined), measured from the worker's perspective. 10 minutes is
# generous for the whiteboard-to-backend demo (which involves an LLM
# call, a vision call, and real code generation/test execution) while
# still catching a genuinely stuck Hands call before it can silently
# stall the entire competition demo for the rest of the event slot.
DEFAULT_TASK_TIMEOUT_SECONDS = 600

# Single source of truth for the /api/iqoo/health "version" field below.
# Update this one constant when the current phase changes — do not
# hardcode the string inline at the call site.
GATEWAY_VERSION = "2.1.1"


class TaskAlreadyActiveError(Exception):
    """Raised by retry_task() when asked to retry a task that hasn't
    reached a terminal status yet — retrying a still-running task would
    create two competing attempts at the same instruction and make
    "which one is real" ambiguous, which is exactly the kind of
    confusing state Phase 3A's retry-safety requirement exists to
    prevent."""


class DemoResetBusyError(Exception):
    """Raised by reset_demo_state() when the worker is mid-task or the
    queue isn't empty — resetting out from under a running task would
    corrupt whatever it's doing without actually stopping it (nothing
    forcibly kills Hands calls — see the module docstring)."""


BRAIN_BUSY_MESSAGE = ("Can't switch the Brain while a task is running or queued. "
                      "Wait for it to finish, or cancel it first.")


class BrainBusyError(Exception):
    """Raised by select_model() when a task is running or queued. Switching
    the Brain mid-task would leave one task's planner, ReAct steps and
    reflection on different models, so it is refused outright rather than
    deferred -- same policy (and same 409 mapping in interfaces/api/server.py)
    as DemoResetBusyError."""


class TaskGateway:
    def __init__(
        self,
        settings=None,
        task_timeout_seconds: int = DEFAULT_TASK_TIMEOUT_SECONDS,
        max_concurrent_tasks: int = 4,
    ):
        if settings is None:
            from config.settings import Settings
            settings = Settings()
        self.settings = settings
        self.task_timeout_seconds = task_timeout_seconds
        self.max_concurrent_tasks = max(1, int(max_concurrent_tasks))

        # Same construction pattern as main.py / telegram_bridge.py.
        from memory.identity import Identity
        from memory.retrieve import MemoryRetriever
        from founder_mode.manager import FounderModeManager
        from core.brain import Brain
        from core.model_manager import ModelManager
        from agent.react_loop import ReactLoop
        from core.tiered_router import TieredExecutionRouter

        self.identity = Identity()
        self.memory = MemoryRetriever()
        self.founder_mode = FounderModeManager(settings=settings)
        self.brain = Brain(settings)
        # Same Settings object Brain/ReactLoop/planner/reflection already
        # share -- selecting a model changes settings.primary_model, which
        # every one of them reads per call, so there is no second copy of
        # "the active model" to keep in sync.
        self.model_manager = ModelManager(settings, self.brain)
        self.react_loop = ReactLoop(settings, founder_mode=self.founder_mode)
        self.tiered_router = TieredExecutionRouter(settings)

        self.task_store = TaskStore()
        self.event_bus = EventBus()
        self.vision_adapter = VisionAdapter(settings)
        self.audio_adapter = AudioAdapter(settings)

        # Phase 3A: a task left non-terminal by a previous process (crash
        # or restart mid-task) has no worker left to ever finish it —
        # recover those immediately so the API never shows a task stuck
        # forever in a phantom "executing" state after a restart.
        self.task_store.recover_orphaned_tasks()

        self._queue: "queue.Queue[str]" = queue.Queue()
        self._active_task_ids: set[str] = set()
        self._active_task_id: Optional[str] = None
        self._active_lock = threading.Lock()
        self._slots = threading.Semaphore(self.max_concurrent_tasks)
        self._stop = threading.Event()
        self._started_at = time.time()
        self._worker = threading.Thread(target=self._worker_loop, daemon=True,
                                         name="iqoo-task-worker")
        self._worker.start()

    # ─── Public API (called by interfaces/api/server.py) ────────────────

    def submit_task(self, instruction: str, input_type: str = "text", attachments=None,
                     retried_from: Optional[str] = None,
                     project_id: Optional[str] = None,
                     project_name: Optional[str] = None,
                     project_context: Optional[str] = None) -> str:
        task_id = self.task_store.create_task(
            instruction,
            input_type,
            attachments,
            retried_from=retried_from,
            project_id=project_id,
            project_name=project_name,
            project_context=project_context,
        )
        self.event_bus.publish(task_id, "received", "Task received by SAM")
        self._queue.put(task_id)
        return task_id

    def get_task(self, task_id: str) -> Optional[dict]:
        return self.task_store.get_task(task_id)

    def list_tasks(self, limit: int = 50) -> list[dict]:
        return self.task_store.list_tasks(limit=limit)

    def cancel_task(self, task_id: str) -> bool:
        return self.task_store.request_cancel(task_id)

    def retry_task(self, task_id: str) -> Optional[str]:
        """Re-submits the original instruction/attachments as a NEW
        task_id, linked back via retried_from for debugging history.
        Does not resume mid-plan — that needs step-level checkpointing,
        which remains out of scope (Phase 3A hardens what exists rather
        than adding new execution semantics).

        Phase 3A: only allowed once the original task has reached a
        terminal status. Retrying a still-active task would create two
        competing attempts at the same instruction racing through the
        same worker/Hands, so raises TaskAlreadyActiveError instead of silently allowing
        it."""
        record = self.task_store.get_task(task_id)
        if not record:
            return None
        if record["status"] not in TERMINAL_STATUSES:
            raise TaskAlreadyActiveError(
                f"Task {task_id} is still '{record['status']}' — cancel it first or wait for it to finish")
        return self.submit_task(
            record["instruction"],
            record["input_type"],
            record["attachments"],
            retried_from=task_id,
            project_id=record.get("project_id"),
            project_name=record.get("project_name"),
            project_context=record.get("project_context"),
        )

    def health(self) -> dict:
        with self._active_lock:
            active = self._active_task_id
            active_list = list(self._active_task_ids)
        worker_alive = self._worker.is_alive()
        brain_reachable = self.brain._check_ollama()
        vision_available = self.vision_adapter.model_available() if brain_reachable else None
        whisper_available = self.audio_adapter.whisper_installed()

        status = "ok" if (worker_alive and brain_reachable) else "degraded"

        return {
            "status": status,
            "worker_alive": worker_alive,
            "brain_reachable": brain_reachable,
            "vision_model_available": vision_available,
            "whisper_available": whisper_available,
            "active_task": active,
            "active_tasks": active_list,
            "queue_depth": self._queue.qsize(),
            "max_workers": self.max_concurrent_tasks,
            "uptime_seconds": round(time.time() - self._started_at, 1),
            "version": GATEWAY_VERSION,
        }

    # ─── Brain (local model) selection ──────────────────────────────────

    def _is_busy(self) -> bool:
        """True while one or more tasks are running or waiting. Callers hold
        self._active_lock, which is what makes "not busy" stay true until
        they release it (the dispatcher takes the same lock before spawning)."""
        return (
            self._active_task_id is not None
            or len(self._active_task_ids) > 0
            or self._queue.qsize() > 0
        )

    def get_brain_status(self) -> dict:
        """Brain/model state for GET /api/models: provider status, the
        selected/fallback/active models, every installed model with its
        compatibility, and whether switching is currently allowed."""
        status = self.model_manager.status()
        with self._active_lock:
            status["busy"] = self._is_busy()
        return status

    def get_model_recommendations(self) -> dict:
        """Hardware-matched model recommendations dynamically populated with latest releases."""
        return self.model_manager.get_recommendations()

    def select_model(self, requested: str) -> dict:
        """Validate `requested` against Ollama, then make it the Brain.

        Raises BrainBusyError while a task is running/queued, and the
        core.model_manager errors (OllamaUnavailableError,
        ModelNotInstalledError, ModelMetadataError, ModelIncompatibleError,
        ModelPersistError) for everything else -- interfaces/api/server.py
        gives each its own HTTP status.

        The slow half (Ollama round trips) runs OUTSIDE _active_lock so a
        health poll or a starting task never waits on the network; only the
        settings write runs under it. A task can therefore never start
        between the busy check and the switch: it either started first
        (refused) or starts after the switch and uses the new model
        throughout.
        """
        with self._active_lock:
            if self._is_busy():
                raise BrainBusyError(BRAIN_BUSY_MESSAGE)
        name = self.model_manager.validate_selection(requested)
        with self._active_lock:
            if self._is_busy():
                raise BrainBusyError(BRAIN_BUSY_MESSAGE)
            self.model_manager.apply_selection(name)
        return self.get_brain_status()

    def reset_demo_state(self) -> int:
        """Phase 3A: clears every task row and all event history. Refuses
        while the worker is busy or the queue is non-empty, so a reset
        can never be issued out from under a task that's actually
        running — the caller (interfaces/api/server.py's /api/iqoo/demo/reset
        endpoint) surfaces DemoResetBusyError as a 409, telling the
        organizer/presenter to cancel or wait first. Never touches
        memory/store.py or founder_mode's store — see
        TaskStore.reset_demo_state's docstring."""
        with self._active_lock:
            active = self._active_task_id
        if active is not None or self._queue.qsize() > 0:
            raise DemoResetBusyError(
                "Cannot reset while a task is active or queued — cancel or wait for it to finish first")
        deleted = self.task_store.reset_demo_state()
        self.event_bus.reset_all()
        logger.warning(f"Demo reset complete: {deleted} task(s) cleared")
        return deleted

    def shutdown(self):
        self._stop.set()

    # ─── Worker ─────────────────────────────────────────────────────────

    def _worker_loop(self):
        while not self._stop.is_set():
            if not self._slots.acquire(timeout=0.5):
                continue
            try:
                task_id = self._queue.get(timeout=0.5)
            except queue.Empty:
                self._slots.release()
                continue
            if self._stop.is_set():
                self._slots.release()
                break
            with self._active_lock:
                self._active_task_ids.add(task_id)
                self._active_task_id = task_id
            threading.Thread(
                target=self._execute_task_slot,
                args=(task_id,),
                daemon=True,
                name=f"iqoo-slot-{task_id[:8]}",
            ).start()

    def _execute_task_slot(self, task_id: str):
        try:
            self._run_task_with_timeout(task_id)
        except Exception as e:
            logger.error(f"Unhandled error processing task {task_id}: {e}", exc_info=True)
            self.task_store.update_status(task_id, "failed", error=str(e))
            self.event_bus.publish(task_id, "failed", f"Unhandled error: {e}")
        finally:
            with self._active_lock:
                self._active_task_ids.discard(task_id)
                if self._active_task_id == task_id or self._active_task_id not in self._active_task_ids:
                    self._active_task_id = next(iter(self._active_task_ids), None)
            self.task_store.cleanup_cancel_event(task_id)
            self._slots.release()

    def _run_task_with_timeout(self, task_id: str):
        """Runs _process_task on a dedicated thread with a hard
        wall-clock ceiling (self.task_timeout_seconds). If it doesn't
        finish in time, the phone is told immediately ('failed', with a
        timeout reason) instead of waiting indefinitely.

        Honest trade-off, documented rather than hidden: this FIFO
        worker thread still blocks until the orphaned _process_task
        thread actually returns before picking up the next queued task.
        Nothing in Python can forcibly stop a thread blocked inside a
        synchronous Hands call or a network request with no timeout of
        its own — the only real way to kill it is to kill the process.
        Letting a second task touch the same (non-concurrency-safe)
        Hands while the first might still be mid-action would be worse
        than a slow recovery, so this waits it out rather than risk that.
        See docs/iqoo/ARCHITECTURE.md's Phase 3A section.
        """
        done = threading.Event()
        error_holder = {}

        def _run():
            try:
                self._process_task(task_id)
            except Exception as e:
                # Belt-and-suspenders: _process_task already catches
                # exceptions inside its own "understanding onward"
                # block, but anything raised earlier (the cancellation
                # pre-checks, or _perceive() itself for a bug other than
                # PerceptionError/PerceptionCancelled) would otherwise
                # propagate out of this thread silently — Python threads
                # swallow uncaught exceptions rather than crashing the
                # process, which would leave the task stuck in whatever
                # non-terminal status it last had, forever. This was a
                # real bug caught while writing
                # tests/test_iqoo_phase3a_offline.py's worker-recovery
                # test, introduced by this exact refactor (moving
                # _process_task onto a nested thread for the timeout
                # watchdog) — fixed before it ever shipped.
                error_holder["exception"] = e
            finally:
                done.set()

        worker_thread = threading.Thread(target=_run, daemon=True,
                                          name=f"iqoo-task-{task_id[:8]}")
        worker_thread.start()
        finished_in_time = done.wait(timeout=self.task_timeout_seconds)

        if finished_in_time:
            if "exception" in error_holder:
                e = error_holder["exception"]
                logger.error(f"Unhandled error processing task {task_id}: {e}", exc_info=True)
                self.task_store.update_status(task_id, "failed", error=str(e))
                self.event_bus.publish(task_id, "failed", f"Unhandled error: {e}")
            return

        logger.warning(f"Task {task_id} exceeded {self.task_timeout_seconds}s — timing out")
        # Best-effort interrupt: react_loop/_perceive check cancel_event
        # between discrete steps, so a task currently between steps
        # (rather than stuck inside one unbounded call) may actually
        # stop promptly even though we don't wait for it to confirm that
        # before reporting failure to the phone.
        self.task_store.get_cancel_event(task_id).set()
        self.task_store.update_status(
            task_id, "failed", error=f"Task timed out after {self.task_timeout_seconds}s")
        self.event_bus.publish(task_id, "failed",
                                f"Task timed out after {self.task_timeout_seconds}s")

        while not done.is_set() and not self._stop.is_set():
            done.wait(timeout=1.0)
        if not done.is_set():
            logger.warning(
                f"Gateway shutting down while task {task_id}'s orphaned thread was still running")

    def _process_task(self, task_id: str):
        record = self.task_store.get_task(task_id)
        if record is None:
            return

        cancel_event = self.task_store.get_cancel_event(task_id)
        if cancel_event.is_set():
            self.task_store.update_status(task_id, "cancelled", result_text="Cancelled before start.")
            self.event_bus.publish(task_id, "cancelled", "Cancelled before execution started")
            return

        instruction = record["instruction"]
        if record["input_type"] != "text":
            self.task_store.update_status(task_id, "perceiving")
            self.event_bus.publish(task_id, "perceiving", "Interpreting attachments")
            try:
                instruction = self._perceive(record, cancel_event)
            except PerceptionCancelled:
                self.task_store.update_status(task_id, "cancelled",
                                               result_text="Cancelled during perception.")
                self.event_bus.publish(task_id, "cancelled", "Cancelled during perception")
                return
            except PerceptionError as e:
                logger.warning(f"Perception failed for task {task_id}: {e}")
                self.task_store.update_status(task_id, "failed", error=str(e))
                self.event_bus.publish(task_id, "failed", f"Couldn't understand the attachment: {e}")
                return
            self.event_bus.publish(task_id, "perceiving", "Attachments understood")

            # Perception adapters make blocking HTTP/model calls that can't
            # be interrupted mid-flight — cancel_event can only be observed
            # before or after each call, never during. Check again here,
            # immediately after perception finishes, so a cancellation
            # requested while a slow vision/audio call was in flight is
            # caught the moment that call returns, rather than silently
            # falling through into brain.process() (which happened, and
            # was a real bug caught by
            # test_gateway_cancellation_during_perception in
            # tests/test_iqoo_phase2_offline.py).
            if cancel_event.is_set():
                self.task_store.update_status(task_id, "cancelled",
                                               result_text="Cancelled after perception completed.")
                self.event_bus.publish(task_id, "cancelled", "Cancelled after perception completed")
                return

        self.task_store.update_status(task_id, "understanding")
        self.event_bus.publish(task_id, "understanding", "Reading your request")

        from core.session import Session
        from core.tiered_router import ExecutionTier
        from licensing.tier import get_tier, PRO, FREE_TIER_MEMORY_RETENTION_DAYS

        # Enrich instruction with workspace/project context when scoped to a project
        effective_instruction = instruction
        proj_id = record.get("project_id")
        proj_name = record.get("project_name")
        proj_ctx = record.get("project_context")
        proj_folder = None
        if proj_id and (not proj_ctx or not proj_name):
            try:
                mem_store = self.memory.get_store(self.settings)
                if mem_store and hasattr(mem_store, "list_projects"):
                    match = next((p for p in mem_store.list_projects() if p.get("id") == proj_id), None)
                    if match:
                        proj_name = proj_name or match.get("name")
                        proj_folder = match.get("folder_path")
                        proj_ctx = proj_ctx or match.get("context")
            except Exception:
                pass
        if proj_name or proj_folder or proj_ctx:
            prefix_parts = [f"[Active Project: {proj_name or proj_id}]"]
            if proj_folder:
                prefix_parts.append(f"Workspace Folder: {proj_folder}")
            if proj_ctx:
                prefix_parts.append(f"Project Context: {proj_ctx}")
            effective_instruction = "\n".join(prefix_parts) + f"\n\nTask: {instruction}"

        try:
            retention_days = None if get_tier(self.settings) == PRO else FREE_TIER_MEMORY_RETENTION_DAYS
            session = Session(
                user_input=effective_instruction,
                identity=self.identity.load(),
                memories=self.memory.retrieve(instruction, self.settings, retention_days=retention_days),
                founder_context=self.founder_mode.get_context(),
                settings=self.settings,
            )

            # Performance: Tier 1 Direct Execution (sub-millisecond bypass for greetings, app control, calculation, and media)
            route_decision = self.tiered_router.route(instruction)
            if route_decision.tier == ExecutionTier.DIRECT:
                if route_decision.action in ("greet", "morning_briefing", "check_plate", "audit", "direct_text"):
                    result_text = route_decision.suggested_text or "Task completed."
                    from core.brain import BrainResponse
                    mock_resp = BrainResponse(text=result_text, action="none")
                    self.task_store.update_status(task_id, "completed", result_text=result_text)
                    self.event_bus.publish(task_id, "completed", result_text)

                    def _bg_direct():
                        try:
                            if not self.settings.incognito:
                                session.save(user_input=instruction, response=mock_resp,
                                             memory_store=self.memory.get_store(self.settings))
                            self.founder_mode.capture_if_relevant(instruction, mock_resp)
                        except Exception as ex:
                            logger.debug(f"Background capture error: {ex}")
                    threading.Thread(target=_bg_direct, daemon=True, name=f"bg-direct-{task_id[:8]}").start()
                    return

                elif route_decision.action:
                    from core.brain import BrainResponse
                    response = BrainResponse(
                        text=route_decision.suggested_text or "",
                        action=route_decision.action,
                        action_payload=route_decision.action_payload or {}
                    )
                else:
                    response = self.brain.process(session)
            else:
                response = self.brain.process(session)

            if cancel_event.is_set():
                self.task_store.update_status(task_id, "cancelled", result_text="Cancelled.")
                self.event_bus.publish(task_id, "cancelled", "Cancelled during understanding")
                return

            final_response = response
            final_status = "completed"  # default: no action was needed, the Brain's
            # direct answer stands as-is (nothing was executed to have failed)

            if response.action and response.action not in (None, "none"):
                def _on_event(phase: str, message: str):
                    self.task_store.update_status(task_id, phase)
                    self.event_bus.publish(task_id, phase, message)

                outcome = self.react_loop.run_planned_task(
                    task=effective_instruction,
                    brain=self.brain,
                    session=session,
                    founder_context=session.founder_context,
                    initial_response=response,
                    cancel_event=cancel_event,
                    on_event=_on_event,
                )
                outcome_text = getattr(outcome, "result", outcome)
                outcome_status = getattr(outcome, "status", "completed")
                final_response = replace(response, text=outcome_text)
                final_status = _OUTCOME_TO_GATEWAY_STATUS.get(
                    outcome_status, "failed")

            final_text = (final_response.text or "").strip()
            if not final_text:
                final_text = "Done." if final_status == "completed" else "The task could not be completed."

            if cancel_event.is_set():
                self.task_store.update_status(task_id, "cancelled", result_text=final_text)
                self.event_bus.publish(task_id, "cancelled", "Cancelled during execution")
                return

            self.task_store.update_status(task_id, final_status, result_text=final_text)
            self.event_bus.publish(task_id, final_status, final_text)

            def _bg_post():
                try:
                    if not self.settings.incognito:
                        saved_response = replace(final_response, text=final_text)
                        session.save(user_input=instruction, response=saved_response,
                                     memory_store=self.memory.get_store(self.settings))
                    self.founder_mode.capture_if_relevant(instruction, replace(final_response, text=final_text))
                except Exception as ex:
                    logger.debug(f"Background post-turn capture error: {ex}")
            threading.Thread(target=_bg_post, daemon=True, name=f"bg-post-{task_id[:8]}").start()

        except Exception as e:
            logger.error(f"Task {task_id} failed: {e}", exc_info=True)
            err_text = f"I hit an error: {e}"
            self.task_store.update_status(task_id, "failed", error=str(e), result_text=err_text)
            self.event_bus.publish(task_id, "failed", err_text)

    def _perceive(self, record: dict, cancel_event) -> str:
        """Turns a non-text task's attachments into a single enriched
        instruction string, then hands that string to the exact same
        brain.process()/run_planned_task() path a text task uses — the
        Brain, Planner, and ReAct loop never know whether the instruction
        originated as typed text or as a phone photo + voice note. This
        is the entire adapter contract: perception produces text context,
        it does not plan or execute anything itself.

        Raises PerceptionError (interpretation failed) or
        PerceptionCancelled (cancel requested mid-perception) — both
        handled distinctly by the caller.
        """
        input_type = record["input_type"]
        attachments = record["attachments"]
        base_instruction = (record["instruction"] or "").strip()

        image_att = next((a for a in attachments if a.get("kind") == "image"), None)
        audio_att = next((a for a in attachments if a.get("kind") == "audio"), None)

        if input_type == "voice" and audio_att is None:
            raise PerceptionError("input_type 'voice' declared but no audio attachment was found")
        if input_type in ("image", "image+text") and image_att is None:
            raise PerceptionError(f"input_type '{input_type}' declared but no image attachment was found")
        if input_type == "image+voice" and (image_att is None or audio_att is None):
            raise PerceptionError("input_type 'image+voice' requires both an image and an audio attachment")

        spoken_text = None
        if audio_att is not None and input_type in ("voice", "image+voice"):
            if cancel_event.is_set():
                raise PerceptionCancelled()
            spoken_text = self.audio_adapter.transcribe(audio_att)
            # Voice Phase A: tell the client what was heard, so a
            # mis-transcription is visible instead of silently steering the
            # task. Structured (data.transcript), not parsed out of the message.
            self.event_bus.publish(record["task_id"], "perceiving", "Heard your voice message",
                                   data={"transcript": spoken_text})

        vision_context = None
        if image_att is not None and input_type in ("image", "image+text", "image+voice"):
            if cancel_event.is_set():
                raise PerceptionCancelled()
            # Prefer the transcribed speech to frame vision's task, not the
            # typed instruction field: the primary demo workflow (PDR
            # section 9) is "speak the real instruction while pointing the
            # camera," so for image+voice the typed `instruction` field is
            # typically just a required placeholder (e.g. "(voice
            # command)"), not the substantive request. Falling back to
            # spoken_text first — not base_instruction first — was a real
            # bug caught by test_gateway_image_voice_task_combines_both in
            # tests/test_iqoo_phase2_offline.py: vision was being framed by
            # the placeholder text instead of what the user actually said.
            vision_instruction = spoken_text or base_instruction or "Describe this image thoroughly."
            vision_context = self.vision_adapter.interpret(image_att, vision_instruction)

        combined = base_instruction
        if spoken_text:
            combined = f"{combined}\n{spoken_text}".strip() if combined else spoken_text
        if vision_context:
            combined = (
                f"{combined}\n\n[Image context — SAM's vision model analysis of the attached photo]\n"
                f"{vision_context}\n[End image context]"
            ).strip()

        if not combined:
            raise PerceptionError("No usable instruction could be derived from the attachments")

        return combined
