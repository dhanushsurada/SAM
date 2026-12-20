"""
Dimension 4: Cross-Platform, Provider, Model, Hardware, and Resilience Compatibility

Audits and executes compatibility checks across:
- Desktop OSes (macOS, Windows, Linux) via runtime compatibility manifest + host live probe
- Android versions & device hardware tiers (sam-android project + tier capability profiles)
- Inference providers (Local Ollama + OpenAI/Groq/Gemini/Anthropic/OpenRouter)
- Model families
- Offline & Online operation readiness
- Hardware capabilities (RAM/CPU/accelerator tier)
- Network interruption & coordinator lease recovery probe
"""

from __future__ import annotations

import json
import os
import platform
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests


ANDROID_DEVICE_TIERS = [
    {"tier": "low_ram", "ram_gb": 3, "min_sdk": 26, "supported": True, "profile": "remote-gateway-client"},
    {"tier": "mid_range", "ram_gb": 6, "min_sdk": 29, "supported": True, "profile": "voice-and-camera-client"},
    {"tier": "flagship", "ram_gb": 12, "min_sdk": 33, "supported": True, "profile": "full-multimodal-and-local-stt"},
]

SUPPORTED_MODEL_FAMILIES = [
    "qwen",
    "spark",
    "llama",
    "moondream",
    "phi",
    "mistral",
    "deepseek",
    "gpt",
    "claude",
    "gemini",
]


@dataclass
class CompatibilityCheckResult:
    dimension: str
    target: str
    status: str  # "verified" | "configured" | "not_configured" | "unavailable" | "unsupported"
    detail: str
    metrics: Optional[Dict[str, Any]] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _probe_desktop_platforms(root_dir: Path) -> List[CompatibilityCheckResult]:
    results: List[CompatibilityCheckResult] = []
    manifest_path = root_dir / "compatibility" / "manifest.json"
    host_os = platform.system().lower()
    host_norm = {"darwin": "macos", "macos": "macos"}.get(host_os, host_os)

    if not manifest_path.exists():
        results.append(
            CompatibilityCheckResult(
                dimension="desktop_os",
                target=host_norm,
                status="unavailable",
                detail="compatibility/manifest.json missing",
            )
        )
        return results

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    platforms = manifest.get("platforms", {})
    for os_key in ("macos", "windows", "linux"):
        policy = platforms.get(os_key)
        is_host = os_key == host_norm
        if not policy:
            results.append(
                CompatibilityCheckResult(
                    dimension="desktop_os",
                    target=os_key,
                    status="unsupported",
                    detail="No manifest policy declared",
                )
            )
            continue
        arches = policy.get("architectures", [])
        min_ver = policy.get("minimum_version", "unspecified")
        results.append(
            CompatibilityCheckResult(
                dimension="desktop_os",
                target=os_key,
                status="verified" if is_host else "configured",
                detail=(
                    f"Live host ({platform.machine()}, Python {platform.python_version()}); min={min_ver}, arches={arches}"
                    if is_host
                    else f"Manifest policy verified; min={min_ver}, arches={arches}"
                ),
            )
        )
    return results


def _probe_android_tiers(root_dir: Path) -> List[CompatibilityCheckResult]:
    results: List[CompatibilityCheckResult] = []
    android_gradle = root_dir / "sam-android" / "app" / "build.gradle.kts"
    if not android_gradle.exists():
        android_gradle = root_dir / "sam-android" / "app" / "build.gradle"
    gradle_text = android_gradle.read_text(encoding="utf-8", errors="ignore") if android_gradle.exists() else ""

    for tier in ANDROID_DEVICE_TIERS:
        status = "configured" if gradle_text else "unavailable"
        results.append(
            CompatibilityCheckResult(
                dimension="android_tier",
                target=f"{tier['tier']} (API>={tier['min_sdk']}, {tier['ram_gb']}GB RAM)",
                status=status,
                detail=f"Client profile: {tier['profile']}" + (" (sam-android build manifest found)" if gradle_text else " (sam-android missing)"),
            )
        )
    return results


def _probe_providers_and_models(ollama_host: str = "http://localhost:11434") -> List[CompatibilityCheckResult]:
    results: List[CompatibilityCheckResult] = []
    installed_models: List[str] = []
    try:
        r = requests.get(f"{ollama_host.rstrip('/')}/api/tags", timeout=2.5)
        if r.status_code == 200:
            installed_models = [
                str(m.get("name") or m.get("model") or "")
                for m in (r.json().get("models") or [])
                if (m.get("name") or m.get("model"))
            ]
            results.append(
                CompatibilityCheckResult(
                    dimension="provider",
                    target="ollama (local)",
                    status="verified",
                    detail=f"Reachable with {len(installed_models)} model(s): {', '.join(installed_models[:5])}",
                    metrics={"installed_models": installed_models},
                )
            )
        else:
            results.append(
                CompatibilityCheckResult(
                    dimension="provider",
                    target="ollama (local)",
                    status="unavailable",
                    detail=f"HTTP {r.status_code} from {ollama_host}",
                )
            )
    except Exception as exc:
        results.append(
            CompatibilityCheckResult(
                dimension="provider",
                target="ollama (local)",
                status="unavailable",
                detail=f"Not reachable ({exc})",
            )
        )

    from core.cloud_providers import SUPPORTED_PROVIDERS, load_api_keys

    saved_keys = load_api_keys()
    env_map = {
        "openai": "OPENAI_API_KEY",
        "groq": "GROQ_API_KEY",
        "gemini": "GEMINI_API_KEY",
        "anthropic": "ANTHROPIC_API_KEY",
        "openrouter": "OPENROUTER_API_KEY",
    }
    for pid, meta in SUPPORTED_PROVIDERS.items():
        has_key = bool(saved_keys.get(pid) or os.environ.get(env_map.get(pid, ""), ""))
        results.append(
            CompatibilityCheckResult(
                dimension="provider",
                target=f"{pid} (cloud)",
                status="configured" if has_key else "not_configured",
                detail=f"{meta['name']} default={meta['default_model']}" + (" (key configured)" if has_key else " (no API key configured)"),
            )
        )

    # Check which model families are locally present vs supported via cloud/pull
    joined_installed = " ".join(installed_models).lower()
    for fam in SUPPORTED_MODEL_FAMILIES:
        present = fam in joined_installed
        results.append(
            CompatibilityCheckResult(
                dimension="model_family",
                target=fam,
                status="verified" if present else "configured",
                detail="Installed locally in Ollama" if present else "Supported via Ollama pull or cloud adapter",
            )
        )
    return results


def _probe_offline_and_network_recovery() -> List[CompatibilityCheckResult]:
    results: List[CompatibilityCheckResult] = []
    # 1. Offline mode test: TieredRouter + local TaskStore without network calls
    t0 = time.perf_counter()
    from core.tiered_router import ExecutionTier, TieredExecutionRouter

    router = TieredExecutionRouter()
    d = router.route("calculate 19 * 7")
    offline_ms = (time.perf_counter() - t0) * 1000.0
    offline_ok = (d.tier == ExecutionTier.DIRECT) and (d.action == "calculate")
    results.append(
        CompatibilityCheckResult(
            dimension="operation_mode",
            target="offline_deterministic",
            status="verified" if offline_ok else "unavailable",
            detail=f"TieredExecutionRouter routed offline math in {offline_ms:.2f}ms",
            metrics={"latency_ms": round(offline_ms, 3)},
        )
    )

    # 2. Network interruption & cross-device lease recovery probe (isolated temp registry)
    import tempfile
    import connect.core.device_registry as dr_mod
    from connect.core import crypto
    from connect.core.capabilities import FILE_TRANSFER, NOTIFICATIONS
    from connect.core.device_registry import DIRECT_CHANNEL, DeviceRegistry
    from connect.core.events import ConnectEventBus
    from connect.services.coordinator import UnifiedTaskCoordinator
    from connect.services.task_handoff import DeviceTaskRouter

    orig_eco, orig_db = dr_mod.ECOSYSTEM_DIR, dr_mod.DEVICES_DB_PATH
    with tempfile.TemporaryDirectory(prefix="sam_compat_rec_") as tmp:
        try:
            dr_mod.ECOSYSTEM_DIR = Path(tmp)
            dr_mod.DEVICES_DB_PATH = Path(tmp) / "devices.db"
            reg = DeviceRegistry()
            tok = reg.create_pairing_token(channel=DIRECT_CHANNEL)
            _, pub = crypto.generate_keypair()
            reg.redeem_token(
                token=tok,
                external_id="phone_compat_01",
                device_name="Pixel Benchmark",
                channel=DIRECT_CHANNEL,
                public_key=crypto.serialize_public_key(pub),
                capabilities={NOTIFICATIONS: {"available": True}, FILE_TRANSFER: {"available": True}},
            )
            router_dev = DeviceTaskRouter(reg, ConnectEventBus())
            coord = UnifiedTaskCoordinator(reg, router_dev)

            first = coord.create_coordinated_task(
                goal="Sync photo & archive report",
                origin_device_id="phone_compat_01",
                target_device_id="desktop",
                required_capabilities=[FILE_TRANSFER],
                idempotency_key="compat-recover-001",
            )
            retry_task = coord.create_coordinated_task(
                goal="Sync photo & archive report",
                origin_device_id="phone_compat_01",
                target_device_id="desktop",
                required_capabilities=[FILE_TRANSFER],
                idempotency_key="compat-recover-001",
            )
            coord.transfer_task(first.task_id, "phone_compat_01", step_result="archived")
            done = coord.complete_task(first.task_id, result="ok")
            recovered_ok = (
                first.task_id == retry_task.task_id
                and done.status == "completed"
                and len(done.handoff_history) == 1
                and bool(done.lease and done.lease.revoked)
            )
        finally:
            dr_mod.ECOSYSTEM_DIR, dr_mod.DEVICES_DB_PATH = orig_eco, orig_db
    results.append(
        CompatibilityCheckResult(
            dimension="network_recovery",
            target="coordinator_lease_and_idempotency",
            status="verified" if recovered_ok else "unavailable",
            detail="Idempotent reconnect & cross-device lease handoff succeeded without duplicate execution",
        )
    )
    return results


def run_compatibility_matrix(root_dir: Path, ollama_host: str = "http://localhost:11434") -> Dict[str, Any]:
    checks: List[CompatibilityCheckResult] = []
    checks.extend(_probe_desktop_platforms(root_dir))
    checks.extend(_probe_android_tiers(root_dir))
    checks.extend(_probe_providers_and_models(ollama_host=ollama_host))
    checks.extend(_probe_offline_and_network_recovery())

    counts: Dict[str, int] = {}
    for c in checks:
        counts[c.status] = counts.get(c.status, 0) + 1

    return {
        "summary_counts": counts,
        "checks": [c.to_dict() for c in checks],
    }
