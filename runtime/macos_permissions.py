"""
Read-only macOS permission diagnostics and failure detection.

Provides a single source of truth for:
  1. Classifying permission-denied outputs from macOS subprocesses (`screencapture`,
     `osascript`) so executors and verifiers do not retry or cascade prompts.
  2. Inspecting SAM's own live macOS Screen Recording, Accessibility, and bundle
     code-signature state without triggering OS permission popups or modifying TCC.
"""

from __future__ import annotations

import ctypes
import logging
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("SAM.Permissions")

SCREEN_RECORDING_DENIED_MARKERS = (
    "could not create image from display",
    "not permitted",
    "permission denied",
    "screen recording was denied",
    "cannot record",
)

AUTOMATION_DENIED_MARKERS = (
    "not authorized to send apple events",
    "(-1743)",
    "automation permission",
)

PERMISSION_FAILURE_MARKERS = (
    "screen recording permission",
    "screencapture failed",
    "could not create image from display",
    "screen recording was denied",
    "automation permission",
    "not authorized to send apple events",
    "(-1743)",
    "permission denied",
)


def is_screen_recording_denied(text: Optional[str]) -> bool:
    """Return True when tool stderr/output indicates macOS Screen Recording denial."""
    if not text:
        return False
    lower = text.lower()
    return any(marker in lower for marker in SCREEN_RECORDING_DENIED_MARKERS)


def is_permission_failure(text: Optional[str]) -> bool:
    """Return True when an error/observation reflects an OS permission denial."""
    if not text:
        return False
    lower = text.lower()
    return any(marker in lower for marker in PERMISSION_FAILURE_MARKERS)


def detect_sam_app_bundle(executable_path: Optional[str] = None) -> Optional[Path]:
    """Return the enclosing `.app` bundle path if running inside a macOS app bundle."""
    candidates = [executable_path or sys.executable, str(Path(__file__).resolve())]
    for candidate in candidates:
        if not candidate:
            continue
        p = Path(candidate).resolve()
        for parent in (p, *p.parents):
            if parent.suffix == ".app" and (parent / "Contents").is_dir():
                return parent
    return None


def _check_codesign(app_path: Path) -> dict[str, Any]:
    """Run read-only `codesign` verification against a macOS `.app` bundle."""
    result: dict[str, Any] = {
        "app_path": str(app_path),
        "valid": False,
        "adhoc": None,
        "detail": "",
    }
    try:
        verify = subprocess.run(
            ["/usr/bin/codesign", "--verify", "--deep", "--strict", str(app_path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        result["valid"] = verify.returncode == 0
        detail = (verify.stderr or verify.stdout or "").strip()
        result["detail"] = detail or ("valid signature" if verify.returncode == 0 else "verification failed")

        info = subprocess.run(
            ["/usr/bin/codesign", "-dv", str(app_path)],
            capture_output=True,
            text=True,
            timeout=10,
        )
        info_text = (info.stderr or "") + "\n" + (info.stdout or "")
        result["adhoc"] = "Signature=adhoc" in info_text
    except Exception as exc:
        result["detail"] = f"codesign check unavailable: {exc}"
    return result


def check_macos_permissions(app_path: Optional[str] = None) -> dict[str, Any]:
    """Return read-only live permission & bundle integrity status for SAM."""
    system = platform.system()
    if system != "Darwin":
        return {
            "platform": system,
            "supported": False,
            "screen_recording": "unknown",
            "accessibility": "unknown",
            "bundle_signature": None,
            "running_from_app": False,
            "stale_signature_suspected": False,
        }

    screen_status = "unknown"
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGPreflightScreenCaptureAccess.restype = ctypes.c_bool
        screen_status = "granted" if bool(cg.CGPreflightScreenCaptureAccess()) else "denied"
    except Exception as exc:
        logger.debug("CGPreflightScreenCaptureAccess check failed: %s", exc)

    ax_status = "unknown"
    try:
        app_svc = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")
        app_svc.AXIsProcessTrusted.restype = ctypes.c_bool
        ax_status = "granted" if bool(app_svc.AXIsProcessTrusted()) else "denied"
    except Exception as exc:
        logger.debug("AXIsProcessTrusted check failed: %s", exc)

    detected_app = Path(app_path) if app_path else detect_sam_app_bundle()
    default_app = Path("/Applications/SAM.app")
    target_app = detected_app or (default_app if default_app.is_dir() else None)
    bundle_sig = _check_codesign(target_app) if target_app and target_app.exists() else None

    running_from_app = detected_app is not None
    sig_broken = bool(bundle_sig and not bundle_sig.get("valid"))
    adhoc_denied = bool(
        bundle_sig
        and bundle_sig.get("adhoc")
        and (screen_status == "denied" or ax_status == "denied")
    )

    return {
        "platform": system,
        "supported": True,
        "screen_recording": screen_status,
        "accessibility": ax_status,
        "bundle_signature": bundle_sig,
        "running_from_app": running_from_app,
        "stale_signature_suspected": bool(sig_broken or adhoc_denied),
    }
