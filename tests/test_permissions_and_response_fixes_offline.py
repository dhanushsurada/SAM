"""Offline regression checks for permission handling, Ollama think=False,
TieredExecutionRouter precision, browser tab inspection, and lifecycle hygiene.

Usage: python3 -B -m pytest tests/test_permissions_and_response_fixes_offline.py
"""

import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from agent.react_loop import ReactLoop, STATUS_FAILED, STATUS_SUCCESS
from agent.verifier import Verifier
from core.brain import Brain
from core.session import Session
from core.tiered_router import ExecutionTier, TieredExecutionRouter
from ears.wake_word import WakeWordListener
from hands.control.controller import ComputerController
from hands.vision.screen_reader import ScreenReader
from runtime.lifecycle.manager import SAMRuntime
from runtime.lifecycle.specs import ProcessSpec


class _FakeSettings:
    primary_model = "SparkLLM/Spark-X2.6-4B:latest"
    fallback_model = "SparkLLM/Spark-X2.6-4B:latest"
    vision_model = "moondream"
    ollama_host = "http://localhost:11434"
    temperature = 0.7
    max_tokens = 1025
    model_context_length = 4096
    ollama_timeout = 30
    incognito = False
    planning_backend = "legacy"
    wake_word_threshold = 0.5


def test_runtime_start_disables_bytecode_in_child_env():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        spec = ProcessSpec(
            name="api",
            command=[sys.executable, "-c", "print('ok')"],
            cwd=tmp,
            ready_check="alive_after_grace",
            grace_seconds=0.01,
            startup_timeout_seconds=1.0,
            cmdline_fragment="python",
        )
        runtime = SAMRuntime(repo_root=tmp, data_dir=tmp, specs=[spec])
        captured_env = {}

        class _FakeProc:
            pid = 99999

            def poll(self):
                return None

            def terminate(self):
                pass

            def wait(self, timeout=None):
                return 0

        def fake_popen(cmd, cwd=None, env=None, **kwargs):
            captured_env.update(env or {})
            return _FakeProc()

        with patch("runtime.lifecycle.manager.subprocess.Popen", side_effect=fake_popen), \
             patch.object(runtime, "_wait_for_ready", return_value=(True, "ok")), \
             patch("runtime.lifecycle.manager.write_state"), \
             patch("runtime.lifecycle.manager.update_phase"):
            res = runtime.start("api")

        assert res.ok is True
        assert captured_env.get("PYTHONDONTWRITEBYTECODE") == "1"


def test_screen_reader_skips_cascade_and_fallback_on_permission_denial():
    reader = ScreenReader(_FakeSettings())
    calls = []

    def denied_run(args, **kwargs):
        calls.append(args[0])
        return SimpleNamespace(returncode=1, stdout="", stderr="could not create image from display")

    with patch("hands.vision.screen_reader.subprocess.run", side_effect=denied_run):
        try:
            reader._take_screenshot()
            raise AssertionError("Expected RuntimeError")
        except RuntimeError as exc:
            assert "Screen Recording" in str(exc)

    assert calls == ["/usr/sbin/screencapture"], f"Expected only Tier 1 call, got {calls}"

    with patch.object(reader, "_take_screenshot", side_effect=RuntimeError("screencapture failed: could not create image from display")), \
         patch.object(reader, "_get_window_context_fallback", side_effect=AssertionError("Should not run fallback")):
        obs = reader.read("check chrome")

    assert "Could not read screen" in obs
    assert "Ready to proceed" not in obs
    ver = Verifier().verify("vision", {}, obs, 0.1)
    assert ver.success is False
    assert Verifier().decide(ver, already_retried=False) == "abort"


def test_controller_get_browser_tabs_and_automation_error():
    controller = ComputerController()

    def fake_osa(script):
        if "every application process" in script:
            return "Finder, Google Chrome, SAM"
        if 'tell application "Google Chrome"' in script:
            return "GitHub - TraceOps\thttps://github.com/dhanushsurada/TraceOps-AI\nGoogle\thttps://www.google.com\n"
        return ""

    with patch("hands.control.controller.IS_MAC", True), \
         patch.object(controller, "_applescript", side_effect=fake_osa):
        out = controller.get_browser_tabs("chrome")

    assert "Google Chrome — 2 open tabs" in out
    assert "GitHub - TraceOps" in out
    assert "https://github.com/dhanushsurada/TraceOps-AI" in out

    def denied_osa(script):
        if "every application process" in script:
            return "Google Chrome"
        raise RuntimeError("osascript failed (exit 1): Not authorized to send Apple events to Google Chrome. (-1743)")

    with patch("hands.control.controller.IS_MAC", True), \
         patch.object(controller, "_applescript", side_effect=denied_osa):
        err = controller.get_browser_tabs("chrome")

    assert "Automation permission was denied" in err
    assert Verifier().verify("control", {"type": "browser_tabs"}, err, 0.1).success is False


def test_react_loop_browser_tabs_and_permission_abort():
    loop = ReactLoop(_FakeSettings())

    class _FakeBrain:
        pass

    session = Session(user_input="what tabs are opened in chrome", identity={}, memories=[], founder_context="", settings=_FakeSettings())
    router_decision = TieredExecutionRouter().route("what tabs are opened in chrome")
    assert router_decision.tier == ExecutionTier.DIRECT
    assert router_decision.action == "control"
    assert router_decision.action_payload == {"type": "browser_tabs", "app": "Google Chrome", "direct": True}

    from core.brain import BrainResponse
    initial = BrainResponse(text="", action="control", action_payload=router_decision.action_payload)

    with patch.object(loop, "_execute_control", return_value="**Google Chrome — 1 open tab**\n1. **Docs** — https://example.com"):
        outcome = loop.run_planned_task("what tabs are opened in chrome", _FakeBrain(), session, initial_response=initial)

    assert outcome.status == STATUS_SUCCESS
    assert "https://example.com" in str(outcome)

    # Vision permission denial must abort in step 1 without repeating 3x
    vision_calls = []

    def fail_vision(payload):
        vision_calls.append(payload)
        return "Could not read screen: Screen Recording permission was denied by macOS."

    with patch.object(loop, "_execute_vision", side_effect=fail_vision):
        bad_initial = BrainResponse(text="Checking screen.", action="vision", action_payload={"task": "read screen"})
        bad_outcome = loop.run_task("read what's on screen", _FakeBrain(), session, initial_response=bad_initial)

    assert bad_outcome.status == STATUS_FAILED
    assert len(vision_calls) == 1
    assert "Screen Recording permission" in str(bad_outcome)


def test_brain_sends_think_false_and_recovers_400_and_empty_content():
    brain = Brain(_FakeSettings())
    sent_payloads = []

    def fake_post(url, json=None, timeout=None, stream=None):
        sent_payloads.append(json)
        if url.endswith("/api/chat"):
            if json.get("think") is False and len(sent_payloads) == 1:
                return SimpleNamespace(status_code=400, text="unknown parameter: think")
            return SimpleNamespace(
                status_code=200,
                json=lambda: {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "thinking": '{"text": "Recovered cleanly.", "action": null, "action_payload": null}',
                    }
                },
            )
        return SimpleNamespace(status_code=200, json=lambda: {})

    session = Session(user_input="summarize python gil", identity={}, memories=[], founder_context="", settings=_FakeSettings())
    with patch("core.brain.requests.post", side_effect=fake_post), \
         patch.object(brain, "_ensure_model", return_value="SparkLLM/Spark-X2.6-4B:latest"):
        resp = brain.process(session)

    assert sent_payloads[0].get("think") is False
    assert "think" not in sent_payloads[1]
    assert resp.text == "Recovered cleanly."
    assert resp.action is None

    # Non-empty fallback on conversational chat() too
    sent_payloads.clear()
    with patch("core.brain.requests.post", side_effect=fake_post), \
         patch.object(brain, "_ensure_model", return_value="SparkLLM/Spark-X2.6-4B:latest"):
        reply = brain.chat("explain gil briefly")

    assert sent_payloads[0].get("think") is False
    assert reply


def test_tiered_router_profiler_not_hijacked_and_multi_platform_handled():
    router = TieredExecutionRouter()

    prof = router.route("Audit my TraceOp Profiler")
    assert prof.action != "audit", f"TraceOp Profiler falsely routed to social audit: {prof}"

    multi = router.route("open and analyze my linkedin, GitHub, insta and twitter profiles")
    assert multi.tier == ExecutionTier.DIRECT
    assert multi.action == "browser"
    urls = multi.action_payload.get("urls") or []
    assert len(urls) == 4, f"Expected all 4 URLs, got {urls}"

    open_multi = router.route("open my linkedin and github")
    assert open_multi.tier == ExecutionTier.DIRECT
    assert open_multi.action == "browser"
    assert len(open_multi.action_payload.get("urls") or []) == 2


def test_wake_word_threshold_not_forced_down():
    assert WakeWordListener._effective_threshold(SimpleNamespace(wake_word_threshold=0.5)) == 0.5
    assert WakeWordListener._effective_threshold(SimpleNamespace(wake_word_threshold=0.65)) == 0.65
    assert WakeWordListener._effective_threshold(SimpleNamespace(wake_word_threshold=0.05)) == 0.15


def test_api_permissions_endpoint_reports_structure():
    from fastapi.testclient import TestClient
    from interfaces.api.server import app

    local_client = TestClient(app, client=("127.0.0.1", 12345))
    resp = local_client.get("/api/permissions")
    assert resp.status_code == 200
    body = resp.json()
    assert "screen_recording" in body
    assert "accessibility" in body
    assert "stale_signature_suspected" in body

    remote_client = TestClient(app, client=("192.168.1.99", 12345))
    assert remote_client.get("/api/permissions").status_code == 403
