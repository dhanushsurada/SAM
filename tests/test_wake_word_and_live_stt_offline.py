"""Offline tests for wake-word matching, live PCM16 transcription, and /api/voice/transcribe."""

import base64
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
from fastapi.testclient import TestClient

from ears.wake_word import match_wake_word
from interfaces.api import server
from multimodal.audio.adapter import AudioAdapter


def test_match_wake_word_variants_and_boundaries():
    res1 = match_wake_word("Hey, SAM, open Chrome")
    assert res1 == {"detected": True, "wake_word": "hey sam", "command_text": "open Chrome"}

    res2 = match_wake_word("Um okay, Sam check status")
    assert res2 == {"detected": True, "wake_word": "okay sam", "command_text": "check status"}

    res3 = match_wake_word("SAM, take a screenshot")
    assert res3 == {"detected": True, "wake_word": "sam", "command_text": "take a screenshot"}

    res4 = match_wake_word("Computer, run diagnostics", custom_wake_word="computer")
    assert res4 == {"detected": True, "wake_word": "computer", "command_text": "run diagnostics"}

    for negative in ("Open Samsung notes", "The same thing happened", "Good morning"):
        res = match_wake_word(negative)
        assert res["detected"] is False


def test_audio_adapter_transcribe_pcm16_normalizes_and_resamples():
    adapter = AudioAdapter(SimpleNamespace(whisper_model="base.en"))
    fake_model = MagicMock()
    fake_model.transcribe.return_value = ([SimpleNamespace(text=" Hey, Sam, open Safari.")], None)
    adapter._stt = SimpleNamespace(_model=fake_model)

    # Tiny <0.1s buffer returns empty string without invoking Whisper
    assert adapter.transcribe_pcm16(b"\x00\x00" * 100, sample_rate=16000) == ""
    assert not fake_model.transcribe.called

    # 0.5s 48kHz PCM16 -> resampled to ~8000 float32 samples at 16kHz
    pcm_48k = (np.ones(24000, dtype=np.int16) * 1000).tobytes()
    transcript = adapter.transcribe_pcm16(pcm_48k, sample_rate=48000, beam_size=1)
    assert transcript == "Hey, Sam, open Safari."
    assert fake_model.transcribe.called
    passed_audio = fake_model.transcribe.call_args.args[0]
    assert passed_audio.dtype == np.float32
    assert len(passed_audio) == 8000


def test_voice_transcribe_and_desktop_ownership_routes():
    client = TestClient(server.app, client=("127.0.0.1", 12345))
    remote = TestClient(server.app, client=("192.168.1.50", 12345))
    pcm = (np.ones(8000, dtype=np.int16) * 500).tobytes()
    b64 = base64.b64encode(pcm).decode("ascii")

    mock_adapter = MagicMock()
    mock_adapter.transcribe_pcm16.return_value = "Hey, SAM, check system health"
    mock_gw = SimpleNamespace(audio_adapter=mock_adapter, settings=SimpleNamespace(wake_word="hey sam"))

    with patch.object(server, "get_gateway", return_value=mock_gw), \
         patch.object(server, "_settings_instance", return_value=mock_gw.settings):
        r_remote = remote.post(
            "/api/voice/transcribe",
            json={"pcm16_base64": b64, "sample_rate": 16000, "mode": "wake"},
        )
        assert r_remote.status_code == 403

        r_wake = client.post(
            "/api/voice/transcribe",
            json={"pcm16_base64": b64, "sample_rate": 16000, "mode": "wake"},
        )
        assert r_wake.status_code == 200
        body = r_wake.json()
        assert body["text"] == "Hey, SAM, check system health"
        assert body["wake_detected"] is True
        assert body["wake_word"] == "hey sam"
        assert body["command_text"] == "check system health"

        r_live = client.post(
            "/api/voice/transcribe",
            json={"pcm16_base64": b64, "sample_rate": 16000, "mode": "live"},
        )
        assert r_live.status_code == 200
        assert r_live.json()["wake_detected"] is False

        # Desktop ownership ping should mark desktop_active=True even for daemon queries
        r_status = client.get("/api/voice/wake-status?role=daemon")
        assert r_status.status_code == 200
        assert r_status.json()["desktop_active"] is True
