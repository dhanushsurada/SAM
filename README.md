# SAM — Sovereign Autonomous Mind

**Local-First Autonomous AI Agent & Cross-Device Orchestration System**

> Local-first · Privacy-respecting · Desktop (macOS / Windows / Linux) + Android + Omnichannel Bridges · Voice & Text · Grounded Benchmarking

[![CI](https://github.com/dhanushsurada/SAM/actions/workflows/ci.yml/badge.svg)](https://github.com/dhanushsurada/SAM/actions/workflows/ci.yml)
[![Desktop & Android](https://img.shields.io/badge/desktop%20%26%20android-v2.1.1-blue.svg)](https://github.com/dhanushsurada/SAM/releases)
[![Python Package](https://img.shields.io/badge/sam--assistant-2.1.2-blue.svg)](pyproject.toml)
[![Frontend Tests](https://img.shields.io/badge/frontend%20tests-154%20passed-brightgreen.svg)](interfaces/desktop/)
[![Python Tests](https://img.shields.io/badge/python%20suite-563%20offline%20tests-brightgreen.svg)](tests/)
[![Benchmarks](https://img.shields.io/badge/benchmarks-105%20tasks%20%C2%B7%208%20categories-purple.svg)](benchmarks/reports/SAM_BENCHMARK_REPORT.md)

---

## Overview

SAM is a local-first AI assistant and cross-device task orchestrator combining deterministic fast-path execution, local LLM inference (Ollama), optional frontier cloud BYOK providers, real-time voice interaction, desktop/browser UI automation, cross-session memory, and cryptography-backed Android companion workflows.

---

## Key Capabilities

### Core Orchestration & AI Engines
- **3-Tier Execution Architecture ([`core/tiered_router.py`](core/tiered_router.py)):**
  - **Tier 1 (Direct Deterministic):** Sub-5 ms execution with zero LLM calls for arithmetic, app open/close, browser tab inspection (AppleScript), morning briefings, local notes queries, screenshots, URL navigation, YouTube playback, WhatsApp scheme messaging, and connected-platform audits.
  - **Tier 2 (Fast Intent):** Single-step intent classification, local search, and mobile notification checks.
  - **Tier 3 (Advanced Reasoning & ReAct):** Multi-step planning and iterative tool execution with post-action verification and bounded retry ([`agent/react_loop.py`](agent/react_loop.py), [`agent/planner.py`](agent/planner.py), [`agent/verifier.py`](agent/verifier.py)).
- **Local-First Models + BYOK Cloud Fallback ([`core/brain.py`](core/brain.py), [`core/cloud_providers.py`](core/cloud_providers.py)):**
  - Runs local models via **Ollama** (including `SparkLLM/Spark-X2.6-4B`, `qwen3.8`, `qwen2.5`, and `moondream` vision) with automatic `think: False` low-latency tool invocation ([`core/ollama_client.py`](core/ollama_client.py)) and streaming token usage/latency telemetry.
  - Optional BYOK cloud providers (**Groq**, **Google Gemini**, **OpenAI**, **Anthropic Claude**, **OpenRouter**) with hardware-aware model recommendations ([`core/model_manager.py`](core/model_manager.py)).
- **OpenJarvis & JEV Extensions:**
  - **System 1 Streaming Reflex ([`core/jev_reflex_engine.py`](core/jev_reflex_engine.py)):** Speculative context injection and low-latency dispatch while speaking.
  - **Morning Briefing ([`core/briefing_agent.py`](core/briefing_agent.py)):** Calendar, priority mail, and local notes digests (`sam_cli.py briefing`).
  - **Multi-Engine Hardware & Energy Profiler ([`core/engine_manager.py`](core/engine_manager.py)):** Detects Apple Silicon Metal, NVIDIA CUDA, and CPU runtimes, probing Ollama, vLLM, llama.cpp, and SGLang.
  - **OpenAI-Compatible Local Server:** Exposes `/v1/chat/completions` and `/v1/models` (`sam_cli.py serve --port 8420`).

### Voice, Wake Word, Live STT & Silent-Mode Priority
- **Hybrid Wake-Word Detection ([`ears/wake_word.py`](ears/wake_word.py)):** Energy-gated local `faster-whisper` phrase detection (supporting `"Hey SAM"`, `"OK SAM"`, and custom phrases) alongside optional `openWakeWord`, automatically yielding when Desktop UI holds the microphone.
- **Simultaneous Live Transcription HUD ([`VoiceListeningOverlay.tsx`](interfaces/desktop/src/features/voice/VoiceListeningOverlay.tsx)):** Displays an animated audio-reactive HUD on activation, streams real-time partial transcription (`Live STT`), lets you click and edit/rectify recognized text inline before submission, and provides an auto-send countdown.
- **Kokoro 82M Neural TTS & Silent-Mode Override ([`mouth/tts.py`](mouth/tts.py), [`mouth/mac_audio.py`](mouth/mac_audio.py)):** Multi-voice preset catalog (`/api/voice/voices`), independent in-app master volume, `1.0x–2.5x` gain boost, and temporary macOS `MacAudioGuard` unmute/restore so SAM can speak clearly even when system media volumes are muted or low.

### Desktop Application (`interfaces/desktop`)
Built with **Tauri v2 + React 19 + TypeScript + Tailwind CSS**:
- **17 Integrated Views + Frameless Quick Assistant (`Cmd+Shift+Space`):**
  - *Workspace:* Home (Command Center), Chat (persistent threads), Tasks (parallel task bar & inline prompt edit/retry), Projects (workspace folders & system prompts).
  - *AI & Models:* Models (`BrainPage`), Skills (`SkillsPage` auto-scanner for Superpowers, Anthropic skills, and custom shell/script skills), Plugins (`PluginsPage` for MCP servers).
  - *Devices & Data:* Connect & Bridges (Android, iOS Siri Shortcuts, Telegram, WhatsApp, shared clipboard), Mobile Companion (`iQOO`/Webview client), Memory, Founder Mode, Ecosystem & TraceOp Hub (`ProfileModal` with Email/SMS verification UX and platform growth audits).
  - *System:* Permissions guard diagnostics, System Diagnostics, Licensing, Onboarding wizard, and Settings.
- **Adaptive Visual System:** Dark mode, layered Light mode, 6 curated color themes + custom hex/color-wheel accent picker, and macOS Dark/Light/Tinted HIG squircle app & tray icons.

### Memory, Sovereign Documents & Security
- **Three-Layer Memory ([`memory/`](memory/)):** SQLite episodic logs & `user_model`, optional ChromaDB semantic vector retrieval, and local Markdown vault indexing with bidirectional daily activity logging (`notes_vault.py`).
- **Founder Mode ([`founder_mode/`](founder_mode/)):** Stores durable operator decisions, taste heuristics, and permanent rejections across sessions.
- **Sovereign Document & Egress Protection ([`sovereign/`](sovereign/)):** Document extraction/chunking, untrusted-document prompt isolation (`document_trust.py`), sensitive value redaction (`redactor.py`), and network egress inspection (`network_guard.py`).

### Cross-Device Coordinator, Android & Omnichannel Bridges
- **Coordinated Execution & Recovery ([`connect/`](connect/)):** Capability-based routing across Desktop and mobile devices, `60s` revocable `ExecutionLease` ownership, idempotency-key deduplication (`create_coordinated_task`) preventing duplicate execution on reconnect, and Ed25519 identity signatures + nonce replay protection ([`connect/core/crypto.py`](connect/core/crypto.py)).
- **Native Android Companion ([`sam-android/`](sam-android/)):** Kotlin Jetpack Compose app (`minSdk 26`, `targetSdk 35`) featuring Ed25519 pairing, local mobile inference (`LiteRT` / `llama.cpp` GGUF), Scoped Storage file transfer with SHA-256 verification, notification listener, and 10-action `AndroidConnectTaskExecutor`.
- **Omnichannel Bridges ([`connect/bridges/`](connect/bridges/), [`interfaces/`](interfaces/)):**
  - **Apple iOS Siri & Action Button (`POST /api/ios/shortcut`):** Accepts voice transcripts from Apple Shortcuts and optionally returns base64 WAV replies.
  - **Telegram & WhatsApp Bridges (`interfaces/telegram/`, `interfaces/whatsapp/`):** Bot pairing, webhooks, and broadcast messaging.
  - **Shared Cross-Device Clipboard & Topology:** Synchronized clipboard endpoints (`/api/bridges/clipboard`).

---

## Hardware & Runtime Compatibility

Policy source: [`compatibility/manifest.json`](compatibility/manifest.json)

| Component | Minimum | Recommended |
|---|---|---|
| **Desktop OS** | macOS 14+ (`arm64` / `x86_64`) · Windows 10/11 (`x86_64`) · Ubuntu/Debian (`x86_64`) | macOS Apple Silicon (M-series) / Windows 11 |
| **Mobile OS** | Android 8.0+ (API 26), `>= 3 GB RAM` | Android 12+ (API 31+), `>= 6 GB RAM` |
| **Python Runtime** | Python 3.11 or 3.12 (bundled in consumer installers) | Python 3.11.x |
| **Memory & Storage** | 8 GB RAM (4B models) · 20 GB free disk | 16 GB+ RAM (14B–27B models) · 50 GB+ free disk |

---

## Installation & Quick Start

### Pre-built Installers (`v2.1.1`)
Download platform installers and SHA-256 manifests from [GitHub Releases](https://github.com/dhanushsurada/SAM/releases):

| macOS 14+ | Windows 10/11 | Linux (Ubuntu/Debian) | Android |
|---|---|---|---|
| `SAM_2.1.1_macos-arm64.dmg`<br>`SAM_2.1.1_macos-x86_64.dmg` | `SAM_2.1.1_windows-x86_64-setup.exe` | `SAM_2.1.1_linux-x86_64.deb`<br>`SAM_2.1.1_linux-x86_64.AppImage` | `SAM_2.1.1_android.apk`<br>`SAM_2.1.1_android.aab` |

### Automated Installer Script
```bash
# macOS & Linux Desktop
curl -fsSL https://raw.githubusercontent.com/dhanushsurada/SAM/main/scripts/install.sh | bash

# Android (via adb)
curl -fsSL https://raw.githubusercontent.com/dhanushsurada/SAM/main/scripts/install.sh | bash -s -- --android

# Windows (PowerShell)
irm https://raw.githubusercontent.com/dhanushsurada/SAM/main/scripts/install.ps1 | iex
```

Local model inference requires [Ollama](https://ollama.com). See [INSTALL.md](INSTALL.md) for platform recovery and environment guidance.

---

## Building from Source & Testing

```bash
# 1. Clone and create Python 3.11/3.12 environment
git clone https://github.com/dhanushsurada/SAM.git
cd SAM
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 2. Desktop UI (requires Node 22+)
cd interfaces/desktop
npm ci
npm test          # 154 unit tests (node --test)
npm run build     # TypeScript check + Vite bundle
cd ../..

# 3. Python test suites (offline suite collects 563 tests)
python -m pytest tests -q --ignore=tests/test_founder_mode_live.py --ignore=tests/test_sovereign_e2e_live.py

# 4. Android unit tests (JDK 17)
cd sam-android && ./gradlew testDebugUnitTest && cd ..
```

---

## Formal Benchmarking Framework (`benchmarks/`)

SAM includes a continuous system-level benchmarking harness in [`benchmarks/`](benchmarks/benchmark_runner.py) designed to evaluate SAM as a full agent orchestrator—not merely routing latency.

### Four Evaluation Dimensions
1. **Inference Cost ([`benchmarks/metrics/cost.py`](benchmarks/metrics/cost.py)):** Tracks input/output tokens, cloud API USD spend, local energy draw + amortized hardware utilization cost, `cost_per_task_usd`, and `cost_per_successful_task_usd`.
2. **Staged Latency ([`benchmarks/metrics/latency.py`](benchmarks/metrics/latency.py)):** Independently records `ttft_ms`, `model_inference_ms`, `routing_ms`, `tool_execution_ms`, `cross_device_comm_ms`, and end-to-end `total_ms` (median `p50` and `p95`), enforcing `validate_stage_integrity` so router-only timings are never misrepresented as total agent speed.
3. **Ground-Truth Task Success ([`benchmarks/metrics/reliability.py`](benchmarks/metrics/reliability.py)):** Evaluates a fixed **105-task dataset (`v1.0.0`)** spanning 8 categories (`reasoning`, `coding` via subprocess unittest execution, `desktop_automation`, `browser_automation`, `system_operations`, `memory`, `cross_device`, `recovery`) against deterministic expected outcomes—never model self-reports.
4. **Compatibility Matrix ([`benchmarks/metrics/compatibility.py`](benchmarks/metrics/compatibility.py)):** Probes OSes, Android tiers, local/cloud providers, model families, offline determinism, and coordinator interrupt/idempotency recovery.

### Running Benchmarks & Regression Checks

```bash
# Offline deterministic stack benchmark + compatibility + baseline report
python benchmarks/benchmark_runner.py --adapters sam openai langgraph autogen crewai --mode local-stack

# Full live SAM run against local Ollama with automatic baseline comparison
python benchmarks/benchmark_runner.py --adapters sam --mode live --model SparkLLM/Spark-X2.6-4B:latest --auto-baseline

# Side-by-side live comparison with OpenAI (requires OPENAI_API_KEY)
OPENAI_API_KEY=sk-... python benchmarks/benchmark_runner.py --adapters sam openai --mode live --openai-model gpt-4o-mini
```

Latest generated report: [`benchmarks/reports/SAM_BENCHMARK_REPORT.md`](benchmarks/reports/SAM_BENCHMARK_REPORT.md) (`local-stack`: `65/65` deterministic subsystem tasks passed, median `6.90 ms`, `p95` `30.36 ms`, `40` generative LLM tasks explicitly marked skipped; competitor adapters explicitly reported `N/A` where API keys or optional SDKs were absent).

---

## CLI Reference (`sam_cli.py`)

```bash
python sam_cli.py doctor                      # Environment, Ollama, Python & permission diagnostics
python sam_cli.py status                      # Active processes (api/voice/telegram) & Ollama health
python sam_cli.py start [api|voice|telegram]  # Start service
python sam_cli.py stop [api|voice|telegram]   # Stop service cleanly
python sam_cli.py restart [api|voice|telegram]# Restart service

python sam_cli.py briefing [--speak]          # Morning briefing (Calendar + Mail + Notes)
python sam_cli.py notes                       # Query local markdown notes vault
python sam_cli.py hardware                    # Detect Apple Silicon / CUDA & inference engines
python sam_cli.py serve --port 8420           # Start OpenAI-compatible HTTP API server

python sam_cli.py ollama [status|pull <m>]    # Check or pull local Ollama models
python sam_cli.py devices                     # List paired Connect devices
python sam_cli.py revoke-device <id>          # Revoke a trusted device
python sam_cli.py memory --limit 10           # Inspect recent episodic memories
python sam_cli.py founder [--all]             # Inspect Founder Mode decisions & taste profile
python sam_cli.py skills                      # List installed & compiled execution skills
python sam_cli.py logs --lines 50             # Tail runtime logs
```

---

## Cross-Device Android Capabilities (`AndroidConnectTaskExecutor`)

| Action | Description | Android Execution Mechanism |
|---|---|---|
| `show_notification` | Displays high-priority private notification | `SamNotifications` / `NotificationManagerCompat` |
| `app_launch` | Launches mobile app by name or package | `AndroidAppLauncher` intent dispatch |
| `view_url` | Opens URL in default mobile browser | `Intent.ACTION_VIEW` |
| `share_content` | Dispatches text/link via Android share sheet | `Intent.ACTION_SEND` chooser |
| `get_notifications` | Reads active notifications for summarization | `SamNotificationListener` |
| `accessibility_click` | Clicks UI node by target text or coordinates | `SamAccessibilityService` |
| `accessibility_type` | Types into focused accessibility node | `AccessibilityNodeInfo.ACTION_SET_TEXT` |
| `accessibility_action` | Performs global Back, Home, or Recents | `performGlobalAction` |
| `receive_file` | Saves transferred file with SHA-256 verification | `SamFileManager` Scoped Storage |
| `local_infer` | Runs on-device mobile inference | `SamMobileInferenceEngine` |

---

## Repository Architecture

```
SAM/
├── main.py                      ← Local daemon/voice/text runtime & task coordinator
├── sam_cli.py                   ← Service lifecycle, diagnostics, model & data CLI
├── config/                      ← Settings schema and local YAML defaults
├── core/                        ← Brain, TieredRouter, JEV reflex, Briefing, EngineManager,
│                                   Instrumentation, MCPHub, SkillsEngine, AuditEngine, Cloud BYOK
├── agent/                       ← Planner, JEV planner, ReAct loop, Reflection & Verifier
├── memory/                      ← SQLite episodic store, ChromaDB semantic retrieval, Notes vault
├── founder_mode/                ← Taste heuristics, persistent decisions & permanent rejections
├── sovereign/                   ← Document ingestion/chunking, Vector knowledge, Redactor, NetworkGuard
├── multimodal/                  ← Vision & audio adapters + media validation
├── hands/                       ← OS Control (AppleScript/PyAutoGUI), Playwright Browser, Terminal, Vision
├── ears/                        ← Hybrid Whisper/openWakeWord wake listener & Whisper STT
├── mouth/                       ← Kokoro/Piper TTS & macOS AudioGuard silent-mode override
├── connect/                     ← Ed25519 crypto, DeviceRegistry, UnifiedTaskCoordinator,
│                                   SecurityPolicy, LAN HTTP/SSE, Remote relay & Omnichannel bridges
├── interfaces/
│   ├── api/                     ← FastAPI server, TaskGateway, Connect/Bridge/iOS routes
│   ├── desktop/                 ← Tauri v2 + React 19 Desktop App & Quick Assistant
│   ├── web/                     ← Mobile companion web interface
│   ├── telegram/                ← Telegram bridge & QR device pairing
│   └── whatsapp/                ← WhatsApp bridge integration
├── sam-android/                 ← Native Kotlin Jetpack Compose Android companion
├── benchmarks/                  ← 4-dimension benchmarking runner, 105-task dataset, adapters & reports
├── compatibility/               ← Cross-platform runtime & dependency manifest
├── runtime/                     ← Environment manager, compatibility verifier, lifecycle & setup state
├── skills/ & docs/              ← Compiled/user skills & architectural/user documentation
└── tests/                       ← Automated Python offline & live verification suites
```

---

## Documentation

- [Documentation Index](docs/README.md)
- [Product User Guide](docs/USER_GUIDE.md)
- [System Architecture](docs/ARCHITECTURE.md)
- [Installation & Recovery Guide](INSTALL.md)
- [Product Roadmap](docs/ROADMAP.md)
- [Mobile Setup & Bridges Guide](docs/guides/MOBILE_SETUP_AND_COMMANDS_GUIDE.md)
- [Feature Acceptance Checklist](docs/FEATURE_ACCEPTANCE_CHECKLIST.md)

---

## Verification Scope

- **Desktop Frontend (`interfaces/desktop`):** `154 passed, 0 failed` (`node --test`), clean `tsc -b && vite build`.
- **Benchmark & Routing Regression Subset (`tests/`):** `7 passed` in `test_benchmark_framework.py` and `43 passed` across all 6 `TieredExecutionRouter` / coordinator / skills / permissions suites (`pytest` on Python 3.11.18).
- **Full Python CI Suite:** Configured in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) across Python `3.11` and `3.12` (`563` collected offline tests excluding `test_founder_mode_live.py` and `test_sovereign_e2e_live.py`).
- **Android CI Suite (`sam-android/`):** `79` `@Test` cases in `sam-android/app/src/test/`, verified via `./gradlew testDebugUnitTest` in CI.

---

## Author

Developed by **Dhanush Surada** — Visakhapatnam, India  
GitHub: [github.com/dhanushsurada](https://github.com/dhanushsurada) · LinkedIn: [linkedin.com/in/dhanushsurada](https://www.linkedin.com/in/dhanushsurada)
