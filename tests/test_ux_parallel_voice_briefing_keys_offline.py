"""
Offline regressions for:
  1. MorningBriefingAgent never auto-launching Mail.app / Calendar.app when closed.
  2. Multi-voice selection, WAV cache keying by voice, and symbol/URL speech sanitization.
  3. Simultaneous parallel multi-task & project-scoped execution in TaskGateway.
  4. Cloud provider key_url metadata and /api/briefing + /api/voice/voices HTTP routes.
"""

import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@dataclass
class _FakeBrainResponse:
    text: str
    action: str = None
    action_payload: dict = None


def test_briefing_agent_does_not_launch_closed_mail_or_calendar():
    from core.briefing_agent import MorningBriefingAgent

    agent = MorningBriefingAgent()
    osascript_scripts = []

    def fake_run(cmd, *args, **kwargs):
        script = cmd[2] if len(cmd) > 2 else ""
        osascript_scripts.append(script)
        # System Events reports neither Calendar nor Mail is running.
        if 'application "System Events"' in script:
            return SimpleNamespace(returncode=0, stdout="false\n", stderr="")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    with patch("core.briefing_agent.IS_MAC", True), patch("core.briefing_agent.subprocess.run", side_effect=fake_run):
        events = agent.get_calendar_events()
        emails = agent.get_unread_emails()

    assert events == []
    assert emails == []
    assert all('tell application "Calendar"' not in s for s in osascript_scripts)
    assert all('tell application "Mail"' not in s for s in osascript_scripts)


def test_tts_cleans_websites_slashes_stars_and_caches_per_voice():
    from mouth.tts import TextToSpeech

    settings = SimpleNamespace(
        tts_engine="kokoro",
        kokoro_voice="af_bella",
        speech_rate=1.0,
        piper_model="en_US-lessac-medium",
    )
    tts = TextToSpeech(settings)

    class _VoiceRecordingKokoro:
        def __init__(self):
            self.calls = []

        def __call__(self, text, voice, speed):
            self.calls.append((text, voice, speed))
            amp = 0.25 if voice == "af_bella" else 0.5
            return iter([("g", "p", np.array([amp, amp], dtype=np.float32))])

    tts._kokoro_pipeline = _VoiceRecordingKokoro()
    tts._kokoro_loaded = True

    wav1 = tts.synthesize_wav("See github.com/JustVugg/colibri-repo **important** --note -> /Users/a/b_c * star")
    cleaned = tts._kokoro_pipeline.calls[0][0]
    assert "http" not in cleaned
    assert "/" not in cleaned
    assert "*" not in cleaned
    assert "_" not in cleaned
    assert "--" not in cleaned
    assert "github.com" in cleaned

    # Switching kokoro_voice must not return the cached WAV from af_bella
    settings.kokoro_voice = "am_adam"
    wav2 = tts.synthesize_wav("Hello world")
    assert wav1 != wav2
    assert len(tts._kokoro_pipeline.calls) == 2

    wav2_bella_first = tts.synthesize_wav("Repeat phrase")
    settings.kokoro_voice = "bf_emma"
    tts.synthesize_wav("Repeat phrase")
    assert [c[1] for c in tts._kokoro_pipeline.calls[-2:]] == ["am_adam", "bf_emma"]
    assert wav2_bella_first != b""


def test_cloud_providers_all_expose_valid_key_urls():
    from core.cloud_providers import SUPPORTED_PROVIDERS, get_providers_status

    providers = get_providers_status()
    assert {p["id"] for p in providers} == set(SUPPORTED_PROVIDERS.keys())
    for p in providers:
        assert p.get("key_url", "").startswith("https://"), f"Missing key_url for {p['id']}"


def test_gateway_executes_project_tasks_simultaneously(tmp_path, monkeypatch):
    import interfaces.api.task_store as task_store_mod

    monkeypatch.setattr(task_store_mod, "IQOO_DIR", tmp_path / "iqoo")
    monkeypatch.setattr(task_store_mod, "TASKS_DB_PATH", tmp_path / "iqoo" / "tasks.db")

    with patch("memory.identity.Identity") as MockIdentity, \
         patch("memory.retrieve.MemoryRetriever") as MockMemory, \
         patch("founder_mode.manager.FounderModeManager") as MockFounder, \
         patch("core.brain.Brain") as MockBrain, \
         patch("agent.react_loop.ReactLoop"), \
         patch("interfaces.api.gateway.VisionAdapter"), \
         patch("interfaces.api.gateway.AudioAdapter"):

        MockIdentity.return_value.load.return_value = {}
        MockMemory.return_value.retrieve.return_value = []
        MockMemory.return_value.get_store.return_value = None
        MockFounder.return_value.get_context.return_value = ""
        MockBrain.return_value._check_ollama.return_value = True

        both_started = threading.Barrier(2, timeout=3.0)
        seen_inputs = []

        def concurrent_brain(session):
            seen_inputs.append(session.user_input)
            both_started.wait()
            return _FakeBrainResponse(text=f"done: {session.user_input}", action=None)

        MockBrain.return_value.process.side_effect = concurrent_brain

        from config.settings import Settings
        from interfaces.api.gateway import TaskGateway

        s = Settings()
        s.incognito = True
        gw = TaskGateway(settings=s, max_concurrent_tasks=3)
        try:
            id_a = gw.submit_task(
                "audit repo",
                project_id="proj-a",
                project_name="Alpha",
                project_context="Folder: /tmp/alpha",
            )
            id_b = gw.submit_task(
                "analyze docs",
                project_id="proj-b",
                project_name="Beta",
                project_context="Folder: /tmp/beta",
            )

            deadline = time.time() + 4.0
            while time.time() < deadline:
                ra = gw.get_task(id_a)
                rb = gw.get_task(id_b)
                if ra["status"] == "completed" and rb["status"] == "completed":
                    break
                time.sleep(0.02)

            assert gw.get_task(id_a)["status"] == "completed"
            assert gw.get_task(id_b)["status"] == "completed"
            assert gw.get_task(id_a)["project_name"] == "Alpha"
            assert gw.get_task(id_b)["project_name"] == "Beta"
            assert any("[Active Project: Alpha]" in txt for txt in seen_inputs)
            assert any("[Active Project: Beta]" in txt for txt in seen_inputs)
        finally:
            gw.shutdown()


def test_http_briefing_and_voices_routes(monkeypatch):
    import interfaces.api.server as server

    settings = SimpleNamespace(
        tts_engine="kokoro",
        kokoro_voice="am_adam",
        speech_rate=1.0,
        api_auth_token="",
    )
    monkeypatch.setattr(server, "_gateway", SimpleNamespace(settings=settings))

    client = TestClient(server.app, client=("127.0.0.1", 12345))
    res_voices = client.get("/api/voice/voices")
    assert res_voices.status_code == 200
    body_voices = res_voices.json()
    assert body_voices["selected_voice"] == "am_adam"
    assert len(body_voices["voices"]) >= 8

    with patch("core.briefing_agent.MorningBriefingAgent.get_calendar_events", return_value=[]), \
         patch("core.briefing_agent.MorningBriefingAgent.get_unread_emails", return_value=[]):
        res_brief = client.get("/api/briefing")
        assert res_brief.status_code == 200
        assert "events" in res_brief.json()
