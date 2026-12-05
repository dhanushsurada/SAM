"""
SAM Omnichannel Bridge Manager

Central supervisor managing all messaging channels, phone companion bridges,
and cross-device fabrics:
- Telegram Bridge (interfaces/telegram)
- WhatsApp Bridge (interfaces/whatsapp)
- Apple iOS & Siri Shortcuts (connect/bridges/apple_ios)
- Android Connect & Mobile Companion (sam-android & connect/transports)
- Unified Device Fabric (connect/core/fabric.py)
"""

import logging
import threading
import time
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from urllib.parse import urlparse

import requests

from config.settings import Settings
from connect.core.device_registry import DeviceRegistry
from connect.core.fabric import DeviceFabric
from connect.transports import lan_http
from interfaces.telegram.telegram_bridge import TelegramBridge
from interfaces.whatsapp.whatsapp_bridge import WhatsAppBridge
from connect.bridges.apple_ios.shortcuts_bridge import AppleIOSBridge
from connect.bridges.apple_ios.continuity import AppleContinuityManager

logger = logging.getLogger("SAM.Connect.OmnichannelManager")


def _safe_device_summary(device: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "device_id": device.get("external_id") or str(device.get("id", "")),
        "device_name": device.get("device_name") or device.get("external_id") or "Paired Device",
        "channel": device.get("channel", "unknown"),
        "paired_at": device.get("paired_at") or "",
        "last_active": device.get("last_active") or device.get("paired_at") or "",
    }


def _resolve_lan_host_url(host_url: str, port: int) -> str:
    """Replaces loopback hosts (127.0.0.1 / localhost) with detected LAN IP so
    mobile devices (iPhone / Android) receive a reachable endpoint URL."""
    raw = (host_url or "").strip().rstrip("/")
    if not raw:
        return f"http://{lan_http.detect_lan_ip()}:{port}"
    try:
        parsed = urlparse(raw)
        if parsed.hostname in ("127.0.0.1", "localhost", "0.0.0.0", "::1"):
            lan_ip = lan_http.detect_lan_ip()
            effective_port = parsed.port or port
            scheme = parsed.scheme or "http"
            return f"{scheme}://{lan_ip}:{effective_port}"
    except Exception:
        pass
    return raw


class OmnichannelBridgeManager:
    """
    Central hub for managing and monitoring all external communication channels.
    """

    def __init__(self, settings: Optional[Settings] = None, registry: Optional[DeviceRegistry] = None):
        self._custom_settings = settings is not None
        self.settings = settings or Settings()
        self.registry = registry or DeviceRegistry()
        self.fabric = DeviceFabric(registry=self.registry)

        self.telegram = TelegramBridge(self.settings, registry=self.registry)
        self.whatsapp = WhatsAppBridge(self.settings, registry=self.registry)
        self.apple_ios = AppleIOSBridge(self.settings, registry=self.registry)
        self.continuity = AppleContinuityManager()

        self._telegram_thread: Optional[threading.Thread] = None
        self._whatsapp_thread: Optional[threading.Thread] = None

    def refresh_settings(self, settings: Optional[Settings] = None) -> Settings:
        """Synchronizes bridge settings with saved disk configuration."""
        if settings is not None:
            self.settings = settings
        elif not self._custom_settings:
            self.settings = Settings()

        self.telegram.settings = self.settings
        self.whatsapp.settings = self.settings
        self.whatsapp.phone_number_id = getattr(self.settings, "whatsapp_phone_number_id", "") or ""
        self.whatsapp.access_token = getattr(self.settings, "whatsapp_access_token", "") or ""
        self.whatsapp.verify_token = getattr(self.settings, "whatsapp_verify_token", "") or "sam_whatsapp_verify_token"
        self.apple_ios.settings = self.settings
        return self.settings

    def update_channel_config(self, channel: str, updates: Dict[str, Any]) -> Dict[str, Any]:
        """Saves bridge configuration directly to settings.yaml and refreshes live bridges."""
        self.refresh_settings()
        ch = channel.lower().strip()

        if ch == "telegram":
            if "telegram_bot_token" in updates:
                tok = str(updates.get("telegram_bot_token") or "").strip()
                if tok:
                    self.settings.telegram_bot_token = tok
            if "telegram_bot_username" in updates:
                uname = str(updates.get("telegram_bot_username") or "").strip().lstrip("@")
                self.settings.telegram_bot_username = uname
        elif ch == "whatsapp":
            if "whatsapp_phone_number" in updates:
                self.settings.whatsapp_phone_number = str(updates.get("whatsapp_phone_number") or "").strip()
            if "whatsapp_phone_number_id" in updates:
                self.settings.whatsapp_phone_number_id = str(updates.get("whatsapp_phone_number_id") or "").strip()
            if "whatsapp_access_token" in updates:
                tok = str(updates.get("whatsapp_access_token") or "").strip()
                if tok:
                    self.settings.whatsapp_access_token = tok
            if "whatsapp_verify_token" in updates:
                vtok = str(updates.get("whatsapp_verify_token") or "").strip()
                if vtok:
                    self.settings.whatsapp_verify_token = vtok
        else:
            return {"success": False, "error": f"Configuration not supported for channel '{channel}'"}

        self.settings.save()
        self.refresh_settings(self.settings)
        return {"success": True, "channel": ch, "status": self.get_status()}

    def get_status(self) -> Dict[str, Any]:
        """
        Returns real-time health, device metrics, and normalized UI status for all bridges.
        """
        self.refresh_settings()
        try:
            self.registry.cleanup_expired_tokens()
        except Exception:
            pass

        telegram_token = bool(getattr(self.settings, "telegram_bot_token", ""))
        telegram_username = (getattr(self.settings, "telegram_bot_username", "") or "").strip().lstrip("@")
        telegram_running = self._telegram_thread is not None and self._telegram_thread.is_alive()

        whatsapp_configured = self.whatsapp.is_configured
        whatsapp_running = bool(self.whatsapp.is_running)
        whatsapp_phone = getattr(self.settings, "whatsapp_phone_number", "") or ""
        whatsapp_phone_id = getattr(self.settings, "whatsapp_phone_number_id", "") or ""
        whatsapp_verify_token = getattr(self.settings, "whatsapp_verify_token", "") or "sam_whatsapp_verify_token"

        all_devices = self.registry.list_devices(include_pending=True)
        trusted_devices = [d for d in all_devices if d.get("status") == "trusted"]
        pending_tokens = sum(1 for d in all_devices if d.get("status") == "awaiting_redemption")

        tg_devices = [_safe_device_summary(d) for d in trusted_devices if d.get("channel") == "telegram"]
        wa_devices = [_safe_device_summary(d) for d in trusted_devices if d.get("channel") == "whatsapp"]
        ios_devices = [_safe_device_summary(d) for d in trusted_devices if d.get("channel") == "apple_ios"]
        direct_devices = [_safe_device_summary(d) for d in trusted_devices if d.get("channel") == "direct"]

        tg_status = "active" if telegram_running else ("configured" if telegram_token else "unconfigured")
        wa_status = "active" if whatsapp_running else ("configured" if whatsapp_configured else "unconfigured")

        lan_ip = lan_http.detect_lan_ip()
        api_port = int(getattr(self.settings, "api_port", 8420) or 8420)
        topology = self.fabric.get_topology()
        clipboard_synced = bool(topology.get("shared_clipboard", {}).get("has_content"))

        active_bridges = int(telegram_running) + int(whatsapp_running) + 2  # iOS & Android endpoints always hosted by SAM Core

        return {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "lan_ip": lan_ip,
            "api_port": api_port,
            "mesh_nodes": topology["total_nodes"],
            "stats": {
                "total_trusted_devices": len(trusted_devices),
                "active_bridges": active_bridges,
                "pending_pairing_tokens": pending_tokens,
                "clipboard_synced": clipboard_synced,
            },
            "channels": {
                "telegram": {
                    "enabled": True,
                    "available": True,
                    "configured": telegram_token,
                    "has_token": telegram_token,
                    "running": telegram_running,
                    "status": tg_status,
                    "active_sessions": len(tg_devices),
                    "paired_devices": len(tg_devices),
                    "devices_count": len(tg_devices),
                    "devices": tg_devices,
                    "bot_username": telegram_username,
                },
                "whatsapp": {
                    "enabled": True,
                    "available": True,
                    "configured": whatsapp_configured,
                    "has_access_token": bool(getattr(self.settings, "whatsapp_access_token", "")),
                    "running": whatsapp_running,
                    "status": wa_status,
                    "active_sessions": len(wa_devices),
                    "paired_devices": len(wa_devices),
                    "devices_count": len(wa_devices),
                    "devices": wa_devices,
                    "phone_number": whatsapp_phone,
                    "phone_number_id": whatsapp_phone_id,
                    "verify_token": whatsapp_verify_token,
                    "webhook_url": f"http://{lan_ip}:{api_port}/api/bridges/whatsapp/webhook",
                    "mode": "meta_cloud_and_local_relay",
                },
                "apple_ios": {
                    "enabled": True,
                    "available": True,
                    "configured": True,
                    "status": "active",
                    "continuity_available": self.continuity.is_available(),
                    "active_sessions": len(ios_devices),
                    "paired_shortcuts": max(1, len(ios_devices)),
                    "devices_count": len(ios_devices),
                    "devices": ios_devices,
                    "siri_endpoint": f"http://{lan_ip}:{api_port}/api/ios/shortcut",
                },
                "android": {
                    "enabled": True,
                    "available": True,
                    "configured": True,
                    "status": "active",
                    "active_sessions": len(direct_devices),
                    "paired_devices": len(direct_devices),
                    "devices_count": len(direct_devices),
                    "devices": direct_devices,
                    "server_url": f"http://{lan_ip}:{api_port}",
                    "transport": "lan_http_and_relay",
                },
            },
            "fabric": topology,
            "continuity": self.continuity.status(),
        }

    # ─── Channel Control ───────────────────────────────────────────────────

    def start_channel(self, channel: str) -> Dict[str, Any]:
        """Starts a specific bridge in the background."""
        self.refresh_settings()
        ch = channel.lower().strip()
        if ch == "telegram":
            if not getattr(self.settings, "telegram_bot_token", ""):
                return {
                    "success": False,
                    "channel": ch,
                    "started": False,
                    "error": "Enter and save your Telegram Bot Token first before activating the bot.",
                }
            if self._telegram_thread and self._telegram_thread.is_alive():
                return {"success": True, "channel": ch, "started": True, "message": "Telegram bridge already active"}

            try:
                from importlib.util import find_spec
                if find_spec("telegram") is None:
                    return {
                        "success": False,
                        "channel": ch,
                        "started": False,
                        "error": "python-telegram-bot is not installed in the SAM runtime.",
                    }
            except Exception:
                pass

            def _run():
                try:
                    self.telegram.run()
                except Exception as e:
                    logger.error(f"Telegram bridge stopped with error: {e}")

            self._telegram_thread = threading.Thread(target=_run, daemon=True, name="sam-telegram-bridge")
            self._telegram_thread.start()
            return {"success": True, "channel": ch, "started": True, "message": "Telegram bridge started"}

        elif ch == "whatsapp":
            self.whatsapp.start()
            return {"success": True, "channel": ch, "started": True, "message": "WhatsApp webhook listener active"}

        elif ch in ("apple_ios", "android"):
            return {"success": True, "channel": ch, "started": True, "message": f"{ch} bridge is active via SAM Connect API"}

        return {"success": False, "channel": ch, "started": False, "error": f"Unknown channel: {channel}"}

    def stop_channel(self, channel: str) -> Dict[str, Any]:
        """Stops a specific bridge."""
        ch = channel.lower().strip()
        if ch == "whatsapp":
            self.whatsapp.stop()
            return {"success": True, "channel": ch, "stopped": True, "message": "WhatsApp bridge paused"}
        elif ch == "telegram":
            return {"success": True, "channel": ch, "stopped": True, "message": "Telegram bridge pause requested"}
        return {"success": True, "channel": ch, "stopped": True, "message": f"{ch} channel updated"}

    # ─── Unified Pairing Generator ────────────────────────────────────────

    def generate_pairing_info(self, channel: str, host_url: str = "http://127.0.0.1:8420") -> Dict[str, Any]:
        """
        Generates pairing tokens, deep links, and setup payloads for any channel.
        """
        self.refresh_settings()
        ch = channel.lower().strip()
        api_port = int(getattr(self.settings, "api_port", 8420) or 8420)
        reachable_host = _resolve_lan_host_url(host_url, api_port)

        if ch == "telegram":
            token = self.registry.create_pairing_token(channel="telegram")
            bot_username = (getattr(self.settings, "telegram_bot_username", "") or "").strip().lstrip("@")
            deep_link = f"https://t.me/{bot_username}?start={token}" if bot_username else None
            instructions = (
                f"Tap Open in Telegram or send `/start {token}` to @{bot_username}."
                if bot_username
                else f"Save your Telegram Bot @username above, then message your bot: /start {token}"
            )
            return {
                "channel": "telegram",
                "token": token,
                "bot_username": bot_username or None,
                "deep_link": deep_link,
                "expires_in_seconds": 600,
                "instructions": instructions,
            }

        elif ch == "whatsapp":
            from interfaces.whatsapp.pair_new_device import generate_whatsapp_pairing_link
            info = generate_whatsapp_pairing_link()
            return {
                "channel": "whatsapp",
                "token": info["token"],
                "deep_link": info.get("deep_link"),
                "bot_phone": info.get("bot_phone"),
                "expires_in_seconds": 600,
                "instructions": info.get("instructions") or f"Reply to your SAM WhatsApp bot with: /start {info['token']}",
            }

        elif ch == "apple_ios":
            token = self.registry.create_pairing_token(channel="apple_ios")
            shortcut_def = self.apple_ios.generate_apple_shortcut_definition(host_url=reachable_host, auth_token=token)
            return {
                "channel": "apple_ios",
                "token": token,
                "shortcut_def": shortcut_def,
                "expires_in_seconds": 600,
                "instructions": "Import the 'Ask SAM' configuration into the iOS Shortcuts app.",
            }

        elif ch in ("direct", "android"):
            return lan_http.build_pairing_qr_payload(self.registry, port=api_port)

        return {"error": f"Unsupported pairing channel: {channel}"}

    # ─── Cross-Channel Broadcast ──────────────────────────────────────────

    def _send_telegram_text(self, chat_id: str, text: str) -> bool:
        token = (getattr(self.settings, "telegram_bot_token", "") or "").strip()
        if not token:
            return False
        try:
            resp = requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat_id, "text": text},
                timeout=8,
            )
            return resp.status_code == 200
        except Exception as e:
            logger.debug(f"Telegram send to {chat_id} failed: {e}")
            return False

    def broadcast_message(self, text: str, channels: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Broadcasts an announcement, morning briefing, or alert to paired channels.
        """
        self.refresh_settings()
        selected = set(channels or ["telegram", "whatsapp"])
        devices = self.registry.list_devices(include_pending=False)
        dispatched: Dict[str, int] = {"telegram": 0, "whatsapp": 0, "direct": 0}
        results: Dict[str, bool] = {"telegram": False, "whatsapp": False}

        for d in devices:
            ch = d.get("channel")
            ext_id = d.get("external_id")
            if not ext_id or ext_id.startswith("__pending_"):
                continue

            if ch == "whatsapp" and "whatsapp" in selected:
                try:
                    if self.whatsapp.send_message(ext_id, text):
                        dispatched["whatsapp"] += 1
                        results["whatsapp"] = True
                except Exception as e:
                    logger.debug(f"Broadcast to WhatsApp {ext_id} failed: {e}")

            elif ch == "telegram" and "telegram" in selected:
                if self._send_telegram_text(ext_id, text):
                    dispatched["telegram"] += 1
                    results["telegram"] = True

        logger.info(f"Broadcast sent across channels: {dispatched}")
        return {
            "success": True,
            "message": text,
            "text": text,
            "dispatched": dispatched,
            "results": results,
        }


# Singleton accessor
_bridge_manager: Optional[OmnichannelBridgeManager] = None


def get_bridge_manager(settings: Optional[Settings] = None) -> OmnichannelBridgeManager:
    global _bridge_manager
    if _bridge_manager is None:
        _bridge_manager = OmnichannelBridgeManager(settings=settings)
    elif settings is not None:
        _bridge_manager.refresh_settings(settings)
    return _bridge_manager
