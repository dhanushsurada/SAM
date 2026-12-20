# SAM Formal System Benchmark Report

## Run Environment & Provenance

- **Timestamp (UTC):** `2026-12-20T08:20:22.375495+00:00`
- **SAM Git Commit:** `341b0ab` (branch `main`, dirty=True)
- **OS & Architecture:** `Darwin 27.3 (arm64)` · Python `3.11.18`
- **Hardware:** `Apple M5` · 10 logical cores · 16.0 GB RAM
- **Dataset Version:** `1.0.0` (`sha256:668c4f1c0dda62fa`)
- **Repetitions per task:** `1`

## 1. Competitor & System Overview

| System | Mode | Model | Health / Availability | Executed / Scheduled | Pass Rate | Median Total Latency | p95 Total Latency | Cost / Successful Task |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SAM | `local-stack` | `local-stack-no-llm` | `ok` | 65/105 | 100.0% | 6.90 ms | 30.36 ms | $0.000001 |
| OpenAI-Agent | `local-stack` | `gpt-4o-mini` | `not_configured` | 0/105 | N/A | N/A | N/A | N/A |
| LangGraph | `local-stack` | `gpt-4o-mini` | `dependency_missing` | 0/105 | N/A | N/A | N/A | N/A |
| AutoGen | `local-stack` | `gpt-4o-mini` | `dependency_missing` | 0/105 | N/A | N/A | N/A | N/A |
| CrewAI | `local-stack` | `gpt-4o-mini` | `dependency_missing` | 0/105 | N/A | N/A | N/A | N/A |

## 2. Detailed Measurements — SAM (`local-stack-no-llm`)

### Dimension 1: Inference Cost & Token Usage

| Metric | Measured Value |
| --- | --- |
| Input tokens (total / avg) | 0 / 0.0 |
| Output tokens (total / avg) | 0 / 0.0 |
| Cloud API cost (total) | $0.000000 |
| Local energy + hardware utilization cost | $0.000069 |
| Total inference cost | $0.000069 |
| Cost per task | $0.000001 |
| Cost per successful task | $0.000001 |

### Dimension 2: Latency Breakdown (Every Stage Measured Independently)

| Stage | Samples | Min | Median (p50) | Mean | p95 | Max |
| --- | --- | --- | --- | --- | --- | --- |
| Time to First Token (TTFT) | 65 | 0.01 ms | 6.85 ms | 26.96 ms | 30.30 ms | 1106.48 ms |
| Model Inference Latency | 65 | 0.00 ms | 0.00 ms | 0.00 ms | 0.00 ms | 0.00 ms |
| Routing Latency | 65 | 0.01 ms | 0.07 ms | 0.08 ms | 0.19 ms | 0.37 ms |
| Tool / Memory Execution | 65 | 0.00 ms | 0.01 ms | 24.70 ms | 30.17 ms | 1106.40 ms |
| Cross-Device Communication | 65 | 0.00 ms | 0.00 ms | 2.17 ms | 10.23 ms | 21.44 ms |
| **Total End-to-End Task Time** | 65 | 0.01 ms | 6.90 ms | 26.99 ms | 30.36 ms | 1106.55 ms |

### Dimension 3: Task Success Rate by Category (Ground-Truth Evaluated)

| Category | Total | Passed | Failed | Success Rate |
| --- | --- | --- | --- | --- |
| `browser_automation` | 10 | 10 | 0 | 100.0% |
| `cross_device` | 12 | 12 | 0 | 100.0% |
| `desktop_automation` | 10 | 10 | 0 | 100.0% |
| `memory` | 15 | 15 | 0 | 100.0% |
| `recovery` | 8 | 8 | 0 | 100.0% |
| `system_operations` | 10 | 10 | 0 | 100.0% |

- Unexecuted tasks in this environment/mode: `40` (`{"skipped": 40}`, not counted as failures or passes).

## 3. Compatibility Matrix (OS, Android, Providers, Models, Resilience)

| Dimension | Target | Status | Observed Detail |
| --- | --- | --- | --- |
| `desktop_os` | `macos` | **verified** | Live host (arm64, Python 3.11.18); min=14.0, arches=['arm64', 'x86_64'] |
| `desktop_os` | `windows` | **configured** | Manifest policy verified; min=10, arches=['x86_64', 'arm64'] |
| `desktop_os` | `linux` | **configured** | Manifest policy verified; min=unspecified, arches=['x86_64', 'arm64'] |
| `android_tier` | `low_ram (API>=26, 3GB RAM)` | **configured** | Client profile: remote-gateway-client (sam-android build manifest found) |
| `android_tier` | `mid_range (API>=29, 6GB RAM)` | **configured** | Client profile: voice-and-camera-client (sam-android build manifest found) |
| `android_tier` | `flagship (API>=33, 12GB RAM)` | **configured** | Client profile: full-multimodal-and-local-stt (sam-android build manifest found) |
| `provider` | `ollama (local)` | **verified** | Reachable with 3 model(s): qwen3.8:27b, moondream:latest, SparkLLM/Spark-X2.6-4B:latest |
| `provider` | `groq (cloud)` | **not_configured** | Groq default=llama-3.3-70b-versatile (no API key configured) |
| `provider` | `gemini (cloud)` | **configured** | Google Gemini default=gemini-2.0-flash (key configured) |
| `provider` | `openai (cloud)` | **not_configured** | OpenAI default=gpt-4o-mini (no API key configured) |
| `provider` | `anthropic (cloud)` | **not_configured** | Anthropic Claude default=claude-3-5-haiku-20241022 (no API key configured) |
| `provider` | `openrouter (cloud)` | **configured** | OpenRouter default=meta-llama/llama-3.3-70b-instruct (key configured) |
| `model_family` | `qwen` | **verified** | Installed locally in Ollama |
| `model_family` | `spark` | **verified** | Installed locally in Ollama |
| `model_family` | `llama` | **configured** | Supported via Ollama pull or cloud adapter |
| `model_family` | `moondream` | **verified** | Installed locally in Ollama |
| `model_family` | `phi` | **configured** | Supported via Ollama pull or cloud adapter |
| `model_family` | `mistral` | **configured** | Supported via Ollama pull or cloud adapter |
| `model_family` | `deepseek` | **configured** | Supported via Ollama pull or cloud adapter |
| `model_family` | `gpt` | **configured** | Supported via Ollama pull or cloud adapter |
| `model_family` | `claude` | **configured** | Supported via Ollama pull or cloud adapter |
| `model_family` | `gemini` | **configured** | Supported via Ollama pull or cloud adapter |
| `operation_mode` | `offline_deterministic` | **verified** | TieredExecutionRouter routed offline math in 0.07ms |
| `network_recovery` | `coordinator_lease_and_idempotency` | **verified** | Idempotent reconnect & cross-device lease handoff succeeded without duplicate execution |

## 2. Detailed Measurements — OpenAI-Agent (`gpt-4o-mini`)

### Dimension 1: Inference Cost & Token Usage

| Metric | Measured Value |
| --- | --- |
| Input tokens (total / avg) | 0 / 0.0 |
| Output tokens (total / avg) | 0 / 0.0 |
| Cloud API cost (total) | $0.000000 |
| Local energy + hardware utilization cost | $0.000000 |
| Total inference cost | $0.000000 |
| Cost per task | $0.000000 |
| Cost per successful task | N/A |

### Dimension 2: Latency Breakdown (Every Stage Measured Independently)

| Stage | Samples | Min | Median (p50) | Mean | p95 | Max |
| --- | --- | --- | --- | --- | --- | --- |
| Time to First Token (TTFT) | 0 | N/A | N/A | N/A | N/A | N/A |
| Model Inference Latency | 0 | N/A | N/A | N/A | N/A | N/A |
| Routing Latency | 0 | N/A | N/A | N/A | N/A | N/A |
| Tool / Memory Execution | 0 | N/A | N/A | N/A | N/A | N/A |
| Cross-Device Communication | 0 | N/A | N/A | N/A | N/A | N/A |
| **Total End-to-End Task Time** | 0 | N/A | N/A | N/A | N/A | N/A |

### Dimension 3: Task Success Rate by Category (Ground-Truth Evaluated)

| Category | Total | Passed | Failed | Success Rate |
| --- | --- | --- | --- | --- |

- Unexecuted tasks in this environment/mode: `105` (`{"not_configured": 105}`, not counted as failures or passes).

## 2. Detailed Measurements — LangGraph (`gpt-4o-mini`)

### Dimension 1: Inference Cost & Token Usage

| Metric | Measured Value |
| --- | --- |
| Input tokens (total / avg) | 0 / 0.0 |
| Output tokens (total / avg) | 0 / 0.0 |
| Cloud API cost (total) | $0.000000 |
| Local energy + hardware utilization cost | $0.000000 |
| Total inference cost | $0.000000 |
| Cost per task | $0.000000 |
| Cost per successful task | N/A |

### Dimension 2: Latency Breakdown (Every Stage Measured Independently)

| Stage | Samples | Min | Median (p50) | Mean | p95 | Max |
| --- | --- | --- | --- | --- | --- | --- |
| Time to First Token (TTFT) | 0 | N/A | N/A | N/A | N/A | N/A |
| Model Inference Latency | 0 | N/A | N/A | N/A | N/A | N/A |
| Routing Latency | 0 | N/A | N/A | N/A | N/A | N/A |
| Tool / Memory Execution | 0 | N/A | N/A | N/A | N/A | N/A |
| Cross-Device Communication | 0 | N/A | N/A | N/A | N/A | N/A |
| **Total End-to-End Task Time** | 0 | N/A | N/A | N/A | N/A | N/A |

### Dimension 3: Task Success Rate by Category (Ground-Truth Evaluated)

| Category | Total | Passed | Failed | Success Rate |
| --- | --- | --- | --- | --- |

- Unexecuted tasks in this environment/mode: `105` (`{"dependency_missing": 105}`, not counted as failures or passes).

## 2. Detailed Measurements — AutoGen (`gpt-4o-mini`)

### Dimension 1: Inference Cost & Token Usage

| Metric | Measured Value |
| --- | --- |
| Input tokens (total / avg) | 0 / 0.0 |
| Output tokens (total / avg) | 0 / 0.0 |
| Cloud API cost (total) | $0.000000 |
| Local energy + hardware utilization cost | $0.000000 |
| Total inference cost | $0.000000 |
| Cost per task | $0.000000 |
| Cost per successful task | N/A |

### Dimension 2: Latency Breakdown (Every Stage Measured Independently)

| Stage | Samples | Min | Median (p50) | Mean | p95 | Max |
| --- | --- | --- | --- | --- | --- | --- |
| Time to First Token (TTFT) | 0 | N/A | N/A | N/A | N/A | N/A |
| Model Inference Latency | 0 | N/A | N/A | N/A | N/A | N/A |
| Routing Latency | 0 | N/A | N/A | N/A | N/A | N/A |
| Tool / Memory Execution | 0 | N/A | N/A | N/A | N/A | N/A |
| Cross-Device Communication | 0 | N/A | N/A | N/A | N/A | N/A |
| **Total End-to-End Task Time** | 0 | N/A | N/A | N/A | N/A | N/A |

### Dimension 3: Task Success Rate by Category (Ground-Truth Evaluated)

| Category | Total | Passed | Failed | Success Rate |
| --- | --- | --- | --- | --- |

- Unexecuted tasks in this environment/mode: `105` (`{"dependency_missing": 105}`, not counted as failures or passes).

## 2. Detailed Measurements — CrewAI (`gpt-4o-mini`)

### Dimension 1: Inference Cost & Token Usage

| Metric | Measured Value |
| --- | --- |
| Input tokens (total / avg) | 0 / 0.0 |
| Output tokens (total / avg) | 0 / 0.0 |
| Cloud API cost (total) | $0.000000 |
| Local energy + hardware utilization cost | $0.000000 |
| Total inference cost | $0.000000 |
| Cost per task | $0.000000 |
| Cost per successful task | N/A |

### Dimension 2: Latency Breakdown (Every Stage Measured Independently)

| Stage | Samples | Min | Median (p50) | Mean | p95 | Max |
| --- | --- | --- | --- | --- | --- | --- |
| Time to First Token (TTFT) | 0 | N/A | N/A | N/A | N/A | N/A |
| Model Inference Latency | 0 | N/A | N/A | N/A | N/A | N/A |
| Routing Latency | 0 | N/A | N/A | N/A | N/A | N/A |
| Tool / Memory Execution | 0 | N/A | N/A | N/A | N/A | N/A |
| Cross-Device Communication | 0 | N/A | N/A | N/A | N/A | N/A |
| **Total End-to-End Task Time** | 0 | N/A | N/A | N/A | N/A | N/A |

### Dimension 3: Task Success Rate by Category (Ground-Truth Evaluated)

| Category | Total | Passed | Failed | Success Rate |
| --- | --- | --- | --- | --- |

- Unexecuted tasks in this environment/mode: `105` (`{"dependency_missing": 105}`, not counted as failures or passes).
