"""
THE EARS — Part 1: Wake Word Detection
Uses energy-gated faster-whisper transcription (with optional openWakeWord
support) for reliable passive listening on "Hey SAM" / "SAM".
Near-zero CPU when quiet. Yields cleanly when SAM Desktop owns the mic.
"""

import collections
import logging
import os
import re
import subprocess
import sys
import threading
import site
import time
from pathlib import Path
from typing import Callable, Dict, Optional

try:
    from config.settings import SAM_DATA_DIR
    _pkgs = SAM_DATA_DIR / "python-packages"
    if _pkgs.exists() and sys.version_info >= (3, 10):
        site.addsitedir(str(_pkgs))
except Exception:
    pass

try:
    import numpy as np
except ImportError:
    np = None

logger = logging.getLogger("SAM.WakeWord")

DEFAULT_WAKE_PREFIXES = ("hey", "ok", "okay", "hi", "hello")


def match_wake_word(phrase: str, custom_wake_word: str = "") -> Dict[str, object]:
    """Match 'Hey SAM', 'OK SAM', 'Hi SAM', leading 'SAM', or custom wake word.

    Handles Whisper punctuation (e.g. 'Hey, Sam, open Chrome') and leading filler
    words before greeting+sam while avoiding false triggers on words like 'same'
    or 'Samsung'.
    """
    if not phrase or not phrase.strip():
        return {"detected": False, "wake_word": "", "command_text": ""}

    raw = phrase.strip()
    custom = (custom_wake_word or "").strip().lower()
    if custom and custom not in ("hey sam", "sam"):
        pattern = re.compile(rf"(?:^|\b){re.escape(custom)}(?:\b|[,!?;:\s]+)", re.IGNORECASE)
        m = pattern.search(raw)
        if m:
            remainder = raw[m.end():].lstrip(" ,.!?;:-").strip()
            return {"detected": True, "wake_word": custom, "command_text": remainder}

    # Greeting + SAM anywhere (allows Whisper comma/phonetic variants like "Hey, Sam" / "He Sam")
    greet_re = re.compile(
        r"\b(?P<greet>hey|he|ok|okay|hi|hello)[,\s]+(?:sam|s\.a\.m\.?)\b[,.!?;:\s]*",
        re.IGNORECASE,
    )
    m = greet_re.search(raw)
    if m:
        matched = f"{m.group('greet').lower()} sam"
        remainder = raw[m.end():].lstrip(" ,.!?;:-").strip()
        return {"detected": True, "wake_word": matched, "command_text": remainder}

    # Standalone "SAM" only at utterance start
    solo_re = re.compile(r"^\s*(?:sam|s\.a\.m\.?)\b[,.!?;:\s]*", re.IGNORECASE)
    m = solo_re.match(raw)
    if m:
        remainder = raw[m.end():].lstrip(" ,.!?;:-").strip()
        return {"detected": True, "wake_word": "sam", "command_text": remainder}

    return {"detected": False, "wake_word": "", "command_text": ""}


class WakeWordListener:
    def __init__(self, settings, callback: Callable):
        self.settings = settings
        self.callback = callback
        self._running = False
        self._paused = False
        self._thread = None
        self._model = None
        self._whisper_model = None
        self._use_keyboard = False
        self._stream = None
        self._last_desktop_check = 0.0
        self._desktop_owns_mic = False

    @staticmethod
    def _effective_threshold(settings) -> float:
        raw = getattr(settings, "wake_word_threshold", 0.5)
        try:
            value = float(0.5 if raw is None else raw)
        except (TypeError, ValueError):
            value = 0.5
        return max(0.15, min(0.95, value))

    def pause(self):
        """Temporarily pause wake word listening (e.g. during STT recording or TTS playback)."""
        self._paused = True
        logger.debug("WakeWordListener paused")

    def resume(self):
        """Resume wake word listening."""
        self._paused = False
        logger.debug("WakeWordListener resumed")

    @staticmethod
    def play_earcon():
        """Plays an immediate crisp system sound (earcon) when wake word is detected."""
        if sys.platform == "darwin":
            for sound in ["/System/Library/Sounds/Ping.aiff", "/System/Library/Sounds/Tink.aiff", "/System/Library/Sounds/Pop.aiff"]:
                if os.path.exists(sound):
                    try:
                        subprocess.Popen(["/usr/bin/afplay", sound], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                        return
                    except Exception:
                        pass
        # Terminal bell fallback
        try:
            sys.stdout.write("\a")
            sys.stdout.flush()
        except Exception:
            pass

    @staticmethod
    def notify_api_wake_event():
        """Optionally broadcast wake event to SAM desktop app via local API server."""
        def _notify():
            try:
                import urllib.request
                import json
                req = urllib.request.Request(
                    "http://127.0.0.1:8420/api/voice/wake-event",
                    data=json.dumps({"detected": True, "timestamp": time.time()}).encode("utf-8"),
                    headers={"Content-Type": "application/json"}
                )
                with urllib.request.urlopen(req, timeout=1.0) as resp:
                    pass
            except Exception:
                pass
        threading.Thread(target=_notify, daemon=True).start()

    def _is_desktop_voice_active(self) -> bool:
        """Yield microphone ownership when SAM Desktop UI is actively managing voice."""
        now = time.time()
        if now - self._last_desktop_check < 3.0:
            return self._desktop_owns_mic
        self._last_desktop_check = now
        try:
            import json
            import urllib.request
            port = getattr(self.settings, "api_port", 8420)
            req = urllib.request.Request(f"http://127.0.0.1:{port}/api/voice/wake-status?role=daemon")
            with urllib.request.urlopen(req, timeout=0.6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                self._desktop_owns_mic = bool(data.get("desktop_active", False))
        except Exception:
            self._desktop_owns_mic = False
        return self._desktop_owns_mic

    def _load_model(self):
        """Load energy-gated Whisper wake-word detector (with openWakeWord fallback)."""
        if np is None:
            logger.warning("numpy not installed — using keyboard fallback for wake word")
            self._model = None
            self._whisper_model = None
            self._use_keyboard = True
            return

        # Primary: faster-whisper for exact phrase matching ("Hey SAM", custom wake_word)
        try:
            from faster_whisper import WhisperModel
            model_name = getattr(self.settings, "whisper_model", "base.en") or "base.en"
            self._whisper_model = WhisperModel(model_name, device="cpu", compute_type="int8")
            logger.info(f"Wake word Whisper detector loaded ({model_name})")
            return
        except Exception as e:
            logger.debug(f"Whisper wake detector unavailable ({e}), trying openWakeWord")

        try:
            import openwakeword
            openwakeword.utils.download_models()

            from openwakeword.model import Model
            self._model = Model(
                wakeword_models=["hey_jarvis", "alexa"],
                inference_framework="onnx"
            )
            logger.info("openWakeWord models loaded (hey_jarvis, alexa)")
        except Exception as e:
            logger.warning(f"Wake word backends unavailable ({e}) — using keyboard fallback")
            self._model = None
            self._use_keyboard = True

    def _listen_loop(self):
        """Main listening loop with exclusive microphone management and earcon feedback."""
        if self._use_keyboard or (self._whisper_model is None and self._model is None):
            logger.info("Keyboard fallback mode active")
            self._keyboard_fallback()
            return

        retry_count = 0
        while self._running:
            if self._is_desktop_voice_active():
                time.sleep(1.0)
                continue

            try:
                import pyaudio
                CHUNK = 1280
                FORMAT = pyaudio.paInt16
                CHANNELS = 1
                RATE = 16000
                CHUNK_SECS = CHUNK / float(RATE)

                audio = pyaudio.PyAudio()
                stream = audio.open(
                    format=FORMAT,
                    channels=CHANNELS,
                    rate=RATE,
                    input=True,
                    frames_per_buffer=CHUNK
                )
                self._stream = stream

                wake_target = getattr(self.settings, "wake_word", "hey sam")
                logger.info(f"Listening for wake word: '{wake_target}'")
                retry_count = 0

                # Rolling 2.4s pre-roll buffer (30 chunks * 80ms = 2.4s)
                ring = collections.deque(maxlen=30)
                speaking = False
                speech_chunks = 0
                silence_chunks = 0
                last_check_ts = 0.0
                # Energy threshold tuned for 16-bit int16 normalized [-1, 1]
                rms_threshold = max(0.008, float(getattr(self.settings, "silence_threshold", 0.01) or 0.01))

                while self._running:
                    if self._paused or self._is_desktop_voice_active():
                        try:
                            stream.stop_stream()
                        except Exception:
                            pass
                        while self._running and (self._paused or self._is_desktop_voice_active()):
                            time.sleep(0.5)
                        if self._running:
                            try:
                                stream.start_stream()
                            except Exception:
                                break
                        ring.clear()
                        speaking = False
                        speech_chunks = 0
                        silence_chunks = 0
                        continue

                    try:
                        raw_data = stream.read(CHUNK, exception_on_overflow=False)
                    except Exception as stream_err:
                        if self._paused:
                            time.sleep(0.1)
                            continue
                        raise stream_err

                    if not raw_data:
                        continue
                    audio_chunk = np.frombuffer(raw_data, dtype=np.int16)
                    detected = False

                    if self._whisper_model is not None:
                        ring.append(audio_chunk)
                        rms = float(np.sqrt(np.mean((audio_chunk.astype(np.float32) / 32768.0) ** 2)))
                        if rms >= rms_threshold:
                            speaking = True
                            speech_chunks += 1
                            silence_chunks = 0
                        elif speaking:
                            silence_chunks += 1

                        now = time.time()
                        should_check = (
                            speaking
                            and len(ring) >= 8
                            and (now - last_check_ts) >= 0.9
                            and (silence_chunks >= 4 or speech_chunks * CHUNK_SECS >= 1.35)
                        )
                        if should_check:
                            last_check_ts = now
                            pcm = np.concatenate(list(ring)).astype(np.float32) / 32768.0
                            segments, _ = self._whisper_model.transcribe(
                                pcm,
                                language="en",
                                beam_size=1,
                                vad_filter=True,
                            )
                            transcript = " ".join(seg.text for seg in segments).strip()
                            if transcript:
                                match = match_wake_word(transcript, wake_target)
                                if match["detected"]:
                                    logger.info(f"Wake word detected via Whisper ('{transcript}')")
                                    detected = True
                            if silence_chunks >= 6 or detected:
                                speaking = False
                                speech_chunks = 0
                                silence_chunks = 0
                                ring.clear()
                    elif self._model is not None:
                        prediction = self._model.predict(audio_chunk)
                        effective_threshold = self._effective_threshold(self.settings)
                        for model_name, score in prediction.items():
                            if score >= effective_threshold:
                                logger.info(f"Wake word detected via {model_name} (score: {score:.2f})")
                                detected = True
                                break

                    if detected:
                        self.play_earcon()
                        self.notify_api_wake_event()

                        self._paused = True
                        try:
                            stream.stop_stream()
                        except Exception:
                            pass

                        try:
                            self.callback()
                        except Exception as cb_err:
                            logger.error(f"Wake word callback failed: {cb_err}", exc_info=True)

                        try:
                            if self._model is not None and hasattr(self._model, "reset"):
                                self._model.reset()
                        except Exception:
                            pass

                        time.sleep(1.0)
                        try:
                            if self._running and not self._is_desktop_voice_active():
                                stream.start_stream()
                        except Exception:
                            pass
                        self._paused = False

                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
                audio.terminate()
                self._stream = None
                break

            except Exception as e:
                logger.warning(f"Wake word audio stream encountered error: {e}")
                retry_count += 1
                if retry_count > 5:
                    logger.error("Audio device repeatedly failed — switching to keyboard fallback")
                    self._keyboard_fallback()
                    break
                time.sleep(2)

    def _keyboard_fallback(self):
        """
        Press ENTER to trigger SAM.
        This is the active mode until openWakeWord models are confirmed working.
        """
        if not sys.stdin or not hasattr(sys.stdin, "isatty") or not sys.stdin.isatty():
            logger.info("Non-interactive daemon environment detected; keyboard fallback waiting passively.")
            while self._running:
                time.sleep(1)
            return

        print("\n" + "="*50)
        print("SAM KEYBOARD MODE")
        print("Press ENTER to speak to SAM")
        print("Type 'quit' to exit")
        print("="*50 + "\n")

        while self._running:
            try:
                user_input = input(">> Press ENTER to activate SAM: ")
                if user_input.lower().strip() == "quit":
                    self._running = False
                    break
                self.play_earcon()
                self.notify_api_wake_event()
                self.callback()
            except (EOFError, KeyboardInterrupt):
                break

    def start(self):
        """Start listening. Blocks until stop() is called."""
        self._running = True
        self._paused = False
        self._load_model()
        self._thread = threading.Thread(target=self._listen_loop, daemon=True)
        self._thread.start()
        self._thread.join()

    def stop(self):
        self._running = False
        self._paused = True
        if self._stream:
            try:
                self._stream.stop_stream()
                self._stream.close()
            except Exception:
                pass
            self._stream = None
        if self._thread:
            self._thread.join(timeout=2)
        logger.info("Wake word listener stopped")
