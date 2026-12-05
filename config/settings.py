"""
SAM Configuration
All persistent data lives in ~/.sam_data — outside the SAM install folder.
Wipe SAM, reinstall, clone fresh — your identity and memory survive.
"""

import yaml
import os
import platform
from pathlib import Path
from dataclasses import dataclass
from typing import Optional
from runtime.config_migrations import SCHEMA_KEY, SETTINGS_SCHEMA_VERSION, migrate_settings_file

CONFIG_PATH = Path(__file__).parent / "settings.yaml"
BASE_DIR = Path(__file__).parent.parent

# All user data lives here — persistent across reinstalls
SAM_DATA_DIR = Path.home() / ".sam_data"

PLATFORM = platform.system()
IS_MAC = PLATFORM == "Darwin"
IS_WIN = PLATFORM == "Windows"


def _ensure_data_dirs():
    """Create ~/.sam_data structure if it doesn't exist."""
    dirs = [
        SAM_DATA_DIR,
        SAM_DATA_DIR / "memory" / "chroma",
        SAM_DATA_DIR / "founder_mode",
        SAM_DATA_DIR / "founder_mode" / "export",
        SAM_DATA_DIR / "skills" / "compiled",
        SAM_DATA_DIR / "logs",
    ]
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)

_ensure_data_dirs()


def validate_assistant_name(name: str) -> str:
    """
    Validates a proposed assistant display name -- used for first-run
    naming (main.py's _run_first_run_setup) and the runtime "name X"
    command. Returns the name unchanged when valid; raises ValueError
    with a specific reason otherwise. Restored (Phase 1 consolidation
    pass) from tests/test_identity_setup_offline.py's contract, which
    is the only surviving specification for this function in this
    checkout (no git history available to recover the original from).
    """
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Assistant name cannot be empty or whitespace-only")
    if len(name) > 50:
        raise ValueError("Assistant name is too long (50 characters max)")
    if any(c in name for c in ("\x00", "\n", "\r")):
        raise ValueError("Assistant name cannot contain control characters")
    return name


@dataclass
class Settings:
    # Identity
    assistant_name: str = "SAM"
    user_name: str = "Dhanush"

    # Brain
    ollama_host: str = "http://localhost:11434"
    model_provider: str = "ollama"  # "ollama" | "groq" | "gemini" | "openai" | "anthropic" | "openrouter"
    primary_model: str = "qwen2.5:14b"
    fallback_model: str = "qwen2.5:7b"
    # True once the user has explicitly chosen primary_model (via
    # ~/.sam_data/settings.yaml, first-run setup, or a runtime model-change
    # command) — guards _select_model()'s RAM-tier auto-detection from
    # silently overwriting that choice on every restart. False means
    # "still on the automatic default," and RAM-tier selection applies.
    model_explicitly_set: bool = False
    model_context_length: int = 8192
    temperature: float = 0.7
    max_tokens: int = 1024
    ollama_timeout: int = 300

    # Ears
    wake_word: str = "hey sam"
    wake_word_threshold: float = 0.5
    whisper_model: str = "base.en"
    whisper_device: str = "auto"
    recording_timeout: float = 8.0
    silence_threshold: float = 0.01

    # Mouth
    tts_engine: str = "kokoro"
    kokoro_voice: str = "af_bella"
    piper_model: str = "en_US-lessac-medium"
    speech_rate: float = 1.0

    # Vision
    vision_model: str = "moondream"
    screenshot_quality: int = 85

    # Memory — all in ~/.sam_data
    chroma_path: str = str(SAM_DATA_DIR / "memory" / "chroma")
    sqlite_path: str = str(SAM_DATA_DIR / "memory" / "episodic.db")
    memory_top_k: int = 5
    embedding_model: str = "nomic-embed-text"

    # Founder Mode — in ~/.sam_data
    founder_mode_enabled: bool = True
    founder_mode_path: str = str(SAM_DATA_DIR / "founder_mode")
    # v2: LLM-based auto-capture (Evidence + Confidence). Falls back to a
    # lightweight heuristic if Ollama/the classifier is unavailable.
    founder_mode_llm_capture: bool = True
    founder_mode_classifier_model: Optional[str] = None  # None -> uses primary_model
    founder_mode_min_confidence_to_show: float = 0.3

    # Phase 1 — Planner + Reflection (agent/planner.py, agent/reflection.py)
    # Both default to reusing primary_model if unset.
    planner_model: Optional[str] = None
    reflection_model: Optional[str] = None

    # Planning replacement. JEV is the bounded decision service; the
    # configured SAM model still generates free-form plan content. Set
    # planning_backend: legacy to roll back without changing the UI.
    planning_backend: str = "jev"
    jev_base_url: str = "http://127.0.0.1:8765"
    jev_model: str = "jev-latest"
    jev_timeout_seconds: float = 2.0

    # main.py execution wiring — real autonomous actions. Default False:
    # commands like rm/mv/sudo/kill get refused with a clear message
    # instead of running silently. Opt in deliberately.
    allow_risky_terminal_commands: bool = False

    # Phase 2 — Telegram bridge (interfaces/telegram/telegram_bridge.py).
    # This is an internet-relay bridge, NOT local-WiFi ecosystem — command
    # text passes through Telegram's servers. See docs/PHASE_2_TELEGRAM_BRIDGE.md.
    telegram_bot_token: str = ""       # from @BotFather
    telegram_bot_username: str = ""    # bot's @username, without the @

    # WhatsApp Omnichannel Bridge (interfaces/whatsapp/whatsapp_bridge.py)
    whatsapp_phone_number_id: str = "" # Meta WhatsApp Cloud API Phone Number ID
    whatsapp_access_token: str = ""    # Permanent System User Access Token from Meta Developer
    whatsapp_verify_token: str = "sam_whatsapp_verify_token" # Webhook challenge verify token
    whatsapp_phone_number: str = ""    # Bot WhatsApp number (international format e.g. +1234567890)

    # iQOO Hackathon 2026 branch — Phone Task Gateway API server
    # (interfaces/api/server.py). Single source of truth for host/port:
    # runtime/lifecycle/specs.py's health_url and sam_cli.py's doctor port
    # check both read these same values, so the server and the things that
    # probe it can never independently drift apart.
    api_host: str = "0.0.0.0"
    api_port: int = 8420
    api_auth_token: str = ""           # Optional bearer token to authenticate API task endpoints

    # Phase 3 — Licensing. Matches the frozen principle: "no hard license
    # enforcement at launch — non-blocking warnings only." Default is a
    # warning at startup if unlicensed/invalid, never a lock-out. Flip to
    # True only once you deliberately want enforcement.
    license_enforcement_enabled: bool = False

    # Sovereign Mode / SIH — sovereign/. Restored (Phase 1 consolidation
    # pass): sovereign/security/network_guard.py, sovereign/tools/,
    # sovereign/ingestion/pipeline.py, and sovereign/knowledge/vector_index.py
    # all already read these directly; api/app.py and api/task_runner.py
    # (sovereign_mode, sovereign_output_dir, sovereign_docs_dir) do too.
    # Defaults are the values those modules' own code already assumed when
    # called without an explicit override (see each module for where each
    # default comes from) — nothing here changes their behavior, it just
    # makes the attribute they were already reading actually exist.
    sovereign_mode: bool = False  # never on by default — opt in explicitly
    sovereign_docs_dir: str = str(SAM_DATA_DIR / "sovereign" / "docs")
    sovereign_output_dir: str = str(SAM_DATA_DIR / "sovereign" / "output")
    sovereign_network_log: str = str(SAM_DATA_DIR / "sovereign" / "network_guard.jsonl")
    sovereign_knowledge_collection: str = "sam_documents"  # per vector_index.py's own module docstring
    sovereign_chunk_size: int = 300     # matches ingestion/pipeline.py's ingest_file() default
    sovereign_chunk_overlap: int = 50   # matches ingestion/pipeline.py's ingest_file() default
    sovereign_top_k: int = 5            # matches search_knowledge.py's own getattr(..., 5) fallback
    sovereign_vision_model: Optional[str] = None  # None -> read_document.py/pipeline.py fall back to vision_model
    sovereign_allowed_hosts: Optional[list] = None  # extra hosts beyond loopback + ollama_host; network_guard.py already treats None as []

    # Skills — in ~/.sam_data
    skills_path: str = str(SAM_DATA_DIR / "skills")
    compiled_skills_path: str = str(SAM_DATA_DIR / "skills" / "compiled")

    # Runtime
    incognito: bool = False
    log_level: str = "INFO"
    log_path: str = str(SAM_DATA_DIR / "logs" / "sam.log")

    # Hardware
    detected_ram_gb: Optional[int] = None
    detected_platform: str = PLATFORM

    def __post_init__(self):
        self._load_yaml()
        # Allow test subclasses or custom subclasses to preserve class-level attribute overrides
        if self.__class__ is not Settings:
            for k, v in self.__class__.__dict__.items():
                if not k.startswith("_") and not callable(v) and not isinstance(v, staticmethod):
                    setattr(self, k, v)
        self._detect_hardware()
        self._select_model()

    def _load_yaml(self):
        # Check ~/.sam_data/settings.yaml first (user overrides)
        user_config = SAM_DATA_DIR / "settings.yaml"
        config_file = user_config if user_config.exists() else CONFIG_PATH
        if config_file.exists():
            if config_file == user_config:
                data = migrate_settings_file(config_file)
            else:
                with open(config_file) as f:
                    data = yaml.safe_load(f) or {}
            for key, value in data.items():
                if hasattr(self, key):
                    setattr(self, key, value)
            # A file that sets primary_model but has no persisted
            # model_explicitly_set of its own (e.g. a hand-written override,
            # or one written before this field existed) is the clearest
            # signal we have that the choice was intentional. If the file
            # DOES carry model_explicitly_set (anything .save() produces
            # always includes it), that persisted value already took effect
            # via the loop above — don't second-guess it either way.
            if "primary_model" in data and "model_explicitly_set" not in data:
                self.model_explicitly_set = True

        # Environment variable overrides for bridges and external credentials
        for env_k, attr_k in [
            ("TELEGRAM_BOT_TOKEN", "telegram_bot_token"),
            ("TELEGRAM_BOT_USERNAME", "telegram_bot_username"),
            ("WHATSAPP_PHONE_NUMBER_ID", "whatsapp_phone_number_id"),
            ("WHATSAPP_ACCESS_TOKEN", "whatsapp_access_token"),
            ("WHATSAPP_VERIFY_TOKEN", "whatsapp_verify_token"),
            ("WHATSAPP_PHONE_NUMBER", "whatsapp_phone_number"),
        ]:
            val = os.getenv(env_k)
            if val:
                setattr(self, attr_k, val)

    def _detect_hardware(self):
        try:
            import subprocess
            if IS_MAC:
                result = subprocess.run(
                    ["sysctl", "-n", "hw.memsize"],
                    capture_output=True, text=True
                )
                self.detected_ram_gb = int(result.stdout.strip()) // (1024 ** 3)
            elif IS_WIN:
                result = subprocess.run(
                    ["wmic", "computersystem", "get", "TotalPhysicalMemory"],
                    capture_output=True, text=True
                )
                lines = [l.strip() for l in result.stdout.strip().split("\n") if l.strip().isdigit()]
                if lines:
                    self.detected_ram_gb = int(lines[0]) // (1024 ** 3)
        except Exception:
            self.detected_ram_gb = 16

    def _select_model(self):
        if self.model_explicitly_set:
            return
        if self.detected_ram_gb is None:
            return
        if self.detected_ram_gb >= 32:
            self.primary_model = "qwen2.5:32b"
        elif self.detected_ram_gb >= 16:
            self.primary_model = "qwen2.5:14b"
        else:
            self.primary_model = "qwen2.5:7b"

    def save(self):
        SAM_DATA_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            k: v for k, v in self.__dict__.items()
            if not k.startswith("_") and not callable(v) and not isinstance(v, staticmethod)
        }
        data[SCHEMA_KEY] = SETTINGS_SCHEMA_VERSION
        with open(SAM_DATA_DIR / "settings.yaml", "w") as f:
            yaml.dump(data, f, default_flow_style=False)

    def apply_model_choice(self, primary: Optional[str] = None,
                           fallback: Optional[str] = None) -> None:
        """
        The one place a Brain model choice is applied and persisted -- shared
        by the desktop/API selector (core/model_manager.py), the runtime
        "model X" command and the first-run model step (main.py), so no
        caller keeps its own copy of "set the field, mark it explicit,
        persist".

        Choosing a primary marks it explicit (model_explicitly_set), which is
        what stops _select_model()'s RAM-tier default from overwriting it on
        the next start. All-or-nothing: if the choice can't be written, the
        in-memory values are put back and the error is re-raised, so the
        runtime never runs on a model the next restart silently forgets.
        Callers validate the names first; this does not.
        """
        changes = {}
        if primary:
            changes["primary_model"] = primary
            changes["model_explicitly_set"] = True
        if fallback:
            changes["fallback_model"] = fallback
        if not changes:
            return
        previous = {key: getattr(self, key) for key in changes}
        for key, value in changes.items():
            setattr(self, key, value)
        try:
            self._persist_model_choice(changes)
        except Exception:
            for key, value in previous.items():
                setattr(self, key, value)
            raise

    @staticmethod
    def _persist_model_choice(changes: dict) -> None:
        """
        Write `changes` into ~/.sam_data/settings.yaml WITHOUT going through
        save(). save() dumps every live field, which would also freeze
        runtime-only state into the file -- the voice loop's "incognito"
        command flips settings.incognito in memory, and persisting that would
        start every future session in incognito mode -- and would bake every
        default and detected value into the user's file.

        Instead: start from the file the loader would actually read (the
        user's settings.yaml, else the repo's config/settings.yaml, else
        nothing), apply only the model keys, and replace the user file
        atomically. Everything else in it stays exactly as it was.
        """
        Settings.persist_overrides(changes)

    @staticmethod
    def persist_overrides(changes: dict) -> None:
        """Atomically persist only explicitly changed user settings.

        Start from the file Settings would actually load, then merge the
        overrides. This keeps unrelated and future settings intact and avoids
        freezing runtime-derived defaults into the user's configuration.
        """
        target = SAM_DATA_DIR / "settings.yaml"
        source = target if target.exists() else CONFIG_PATH
        data = {}
        if source.exists():
            with open(source) as f:
                data = yaml.safe_load(f) or {}
        data.update(changes)
        data[SCHEMA_KEY] = SETTINGS_SCHEMA_VERSION
        SAM_DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(target.name + ".tmp")
        with open(tmp, "w") as f:
            yaml.dump(data, f, default_flow_style=False)
        os.replace(tmp, target)

    @staticmethod
    def data_dir() -> Path:
        return SAM_DATA_DIR
