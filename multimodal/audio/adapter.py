"""
SAM Multimodal — Audio Adapter.

(Moved here in Phase 3A.5 — originated as iqoo/audio_adapter.py during
Phase 2 of the iQOO hackathon branch. Generic audio-transcription
capability with no iQOO/vivo dependency; iqoo/audio_adapter.py now
forwards here for backward compatibility.)

Transcribes an uploaded phone recording using SAM's existing Whisper
infrastructure (ears/stt.py::SpeechToText). Does NOT create a second
speech system.

Design note / known coupling (flagged honestly, see PROGRESS.md and the
Phase 2 completion report): ears/stt.py's public method, `listen()`,
records from a LOCAL microphone via pyaudio and transcribes what it
just recorded — it has no entry point for "transcribe this file I
already have," because it was never asked to have one until now. Rather
than modify ears/stt.py (a file outside iqoo/, which the Phase 2
instructions require stopping to justify before touching), this adapter
reuses SpeechToText's model-loading method (`_load_model()`, which
carries the real value: faster-whisper import handling, Apple Silicon
device detection, lazy-load caching, and the speech_recognition
fallback flag) and its loaded model object directly, feeding it an
uploaded file instead of a live recording.

This is a deliberate, documented trade-off: it reaches into two
underscore-prefixed attributes of another module's class instead of a
clean public method. The correct long-term fix — adding a
`transcribe_file(path)` public method to SpeechToText itself — is a
three-line additive change to ears/stt.py that was NOT made in this
phase, specifically to honor the instruction to stop and explain before
touching any file outside iqoo/, client/, tests/, docs/iqoo/. It's
recommended as a fast-follow (see PROGRESS.md "Next Action").
"""

import base64
import contextlib
import io
import logging
import os
import tempfile
import threading
import wave

from multimodal.errors import PerceptionError
from multimodal.media_validation import AUDIO_MIME_SUFFIX, MAX_AUDIO_BYTES

logger = logging.getLogger("SAM.iQOO.Audio")


class AudioAdapter:
    def __init__(self, settings):
        self.settings = settings
        self._stt = None  # lazy ears.stt.SpeechToText instance, for model reuse only
        self._transcribe_lock = threading.Lock()

    def _get_stt(self):
        # An instance without a model was built while faster-whisper was
        # missing. If it has been installed since (Diagnostics -> "Install
        # speech-input"), build a fresh one instead of staying on the
        # WAV-only fallback until SAM restarts.
        if self._stt is not None and self._stt._model is None and self.whisper_installed():
            self._stt = None
        if self._stt is None:
            from ears.stt import SpeechToText  # existing SAM STT, not duplicated
            stt = SpeechToText(self.settings)
            stt._load_model()  # reuse existing lazy-load/device-detection/fallback logic verbatim
            # Cached only once the load did not raise: a failed first-use
            # model download (offline, say) must be retried on the next
            # request, not remembered as a half-built instance.
            self._stt = stt
        return self._stt

    def transcribe(self, attachment: dict) -> str:
        """attachment: {"kind": "audio", "mime_type": ..., "data": <base64>}.
        Returns the transcript. Raises PerceptionError on any failure —
        including a genuinely silent/empty recording, so a task never
        silently proceeds with a missing instruction."""
        # Validate/decode the attachment BEFORE acquiring the STT model.
        # _get_stt() can trigger a real, first-use, network-dependent
        # Whisper model load; without that fixed order, malformed input
        # pays for (and can fail on) a model load before ever reaching
        # this validation, surfacing a confusing network/model error
        # instead of the actual problem. Fail fast on bad input; only
        # load the model once input is known-good.
        try:
            audio_bytes = base64.b64decode(attachment["data"], validate=True)
        except Exception as e:
            raise PerceptionError(f"Could not decode audio attachment: {e}") from e

        try:
            stt = self._get_stt()
        except Exception as e:
            # Most often the first-use Whisper model download failing. Say so
            # (a PerceptionError is shown to the user as the reason; any
            # other exception would surface as an "unhandled error").
            raise PerceptionError(
                f"Could not load the speech model: {e}. SAM downloads it the first "
                f"time you use voice, so check your internet connection and try again."
            ) from e

        suffix = AUDIO_MIME_SUFFIX.get(attachment.get("mime_type", ""), ".bin")
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as f:
            tmp_path = f.name
            f.write(audio_bytes)

        try:
            if stt._model is not None:
                return self._transcribe_with_whisper(stt, tmp_path)
            return self._transcribe_with_fallback(tmp_path, suffix)
        finally:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)

    def transcribe_pcm16(self, pcm_bytes: bytes, sample_rate: int = 16000, beam_size: int = 1) -> str:
        """Fast in-memory transcription of raw signed 16-bit mono PCM bytes.

        Designed for real-time live transcription and wake-word spotting: avoids
        temp-file / container decoding overhead and returns "" quietly on silence.
        """
        if not pcm_bytes or len(pcm_bytes) < 3200:  # < 0.1s at 16kHz
            return ""
        if len(pcm_bytes) > MAX_AUDIO_BYTES:
            raise PerceptionError("Audio stream chunk exceeds maximum size")
        usable = len(pcm_bytes) - (len(pcm_bytes) % 2)
        if usable <= 0:
            return ""
        if sample_rate <= 0:
            sample_rate = 16000

        stt = self._get_stt()
        if stt._model is not None:
            import numpy as np
            samples = np.frombuffer(pcm_bytes[:usable], dtype=np.int16).astype(np.float32) / 32768.0
            if sample_rate != 16000 and samples.size > 1:
                target_len = max(1, int(round(samples.size * 16000.0 / float(sample_rate))))
                x_old = np.linspace(0.0, 1.0, num=samples.size, endpoint=False)
                x_new = np.linspace(0.0, 1.0, num=target_len, endpoint=False)
                samples = np.interp(x_new, x_old, samples).astype(np.float32)

            lock = getattr(self, "_transcribe_lock", None) or contextlib.nullcontext()
            with lock:
                segments, _ = stt._model.transcribe(
                    samples,
                    language="en",
                    beam_size=beam_size,
                    vad_filter=True,
                    vad_parameters={"min_silence_duration_ms": 250, "speech_pad_ms": 150},
                )
                return " ".join(seg.text for seg in segments).strip()

        # Fallback to in-memory WAV for speech_recognition
        buf = io.BytesIO()
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(pcm_bytes[:usable])
        buf.seek(0)
        try:
            import speech_recognition as sr
            recognizer = sr.Recognizer()
            with sr.AudioFile(buf) as source:
                audio = recognizer.record(source)
            return (recognizer.recognize_google(audio) or "").strip()
        except Exception:
            return ""

    def _transcribe_with_whisper(self, stt, tmp_path: str) -> str:
        try:
            # Same call shape as ears/stt.py::listen() — faster-whisper
            # decodes most container formats (webm/mp4/ogg/wav) itself via
            # PyAV, so no manual audio conversion is needed here.
            lock = getattr(self, "_transcribe_lock", None) or contextlib.nullcontext()
            with lock:
                segments, info = stt._model.transcribe(
                    tmp_path, language="en", beam_size=5, vad_filter=True
                )
                transcript = " ".join(seg.text for seg in segments).strip()
        except Exception as e:
            raise PerceptionError(f"Whisper transcription failed: {e}") from e

        if not transcript:
            raise PerceptionError(
                "Transcription produced no text — the recording may be silent or too short")
        logger.info(f"Transcribed: '{transcript}'")
        return transcript

    def _transcribe_with_fallback(self, tmp_path: str, suffix: str) -> str:
        # ears/stt.py's own fallback (speech_recognition + Google) only
        # accepts WAV/AIFF/FLAC via sr.AudioFile — honestly refuse rather
        # than silently mis-transcribing or crashing on webm/ogg/mp4,
        # which is what a phone browser's MediaRecorder actually produces
        # most often.
        if suffix not in (".wav", ".aiff", ".flac"):
            raise PerceptionError(
                f"No faster-whisper installed, and the fallback speech recognizer only "
                f"supports WAV/AIFF/FLAC audio (got {suffix}). Install faster-whisper "
                f"for full format support."
            )
        try:
            import speech_recognition as sr
            recognizer = sr.Recognizer()
            with sr.AudioFile(tmp_path) as source:
                audio = recognizer.record(source)
            transcript = recognizer.recognize_google(audio)
        except Exception as e:
            raise PerceptionError(f"Fallback speech recognition failed: {e}") from e

        if not transcript.strip():
            raise PerceptionError("Fallback transcription produced no text")
        return transcript

    @staticmethod
    def whisper_installed() -> bool:
        """Phase 3A health diagnostic: cheap check for whether
        faster-whisper is importable, without loading any model weights.
        A False result means transcription will fall back to the
        WAV/AIFF/FLAC-only speech_recognition path — useful for the
        phone/organizer to know before a demo, not just after a failed
        voice task."""
        try:
            import faster_whisper  # noqa: F401
            return True
        except ImportError:
            return False
