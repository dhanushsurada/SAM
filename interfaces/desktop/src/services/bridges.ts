import { isNative, runtimeApiBaseUrl } from "../lib/native.ts";

export interface ChannelDeviceSummary {
  device_id: string;
  device_name: string;
  channel: string;
  paired_at: string;
  last_active: string;
}

export interface ChannelStatus {
  enabled?: boolean;
  available: boolean;
  configured: boolean;
  running?: boolean;
  status: "active" | "configured" | "unconfigured" | "disabled" | "offline";
  active_sessions?: number;
  paired_devices?: number;
  devices_count: number;
  devices?: ChannelDeviceSummary[];
  bot_username?: string;
  has_token?: boolean;
  has_access_token?: boolean;
  phone_number?: string;
  phone_number_id?: string;
  verify_token?: string;
  webhook_url?: string;
  webhook_status?: string;
  continuity_available?: boolean;
  paired_shortcuts?: number;
  siri_endpoint?: string;
  server_url?: string;
  transport?: string;
  mode?: string;
}

export interface BridgesStatusResponse {
  timestamp: string;
  lan_ip: string;
  api_port: number;
  mesh_nodes: number;
  stats: {
    total_trusted_devices: number;
    active_bridges: number;
    pending_pairing_tokens: number;
    clipboard_synced: boolean;
  };
  channels: {
    telegram: ChannelStatus;
    whatsapp: ChannelStatus;
    apple_ios: ChannelStatus;
    android: ChannelStatus;
  };
  fabric?: FabricTopologyResponse;
}

export interface BridgePairingResponse {
  channel?: string;
  v?: string;
  token?: string;
  host?: string;
  port?: number;
  expires_at?: string;
  bot_username?: string | null;
  bot_phone?: string | null;
  deep_link?: string | null;
  qr_code?: string;
  instructions?: string;
  shortcut_def?: {
    name?: string;
    endpoint?: string;
    method?: string;
    headers?: Record<string, string>;
    body_template?: Record<string, unknown>;
    instructions?: string[];
  };
  expires_in_seconds?: number;
}

export interface BridgeConfigPayload {
  telegram_bot_token?: string;
  telegram_bot_username?: string;
  whatsapp_phone_number?: string;
  whatsapp_phone_number_id?: string;
  whatsapp_access_token?: string;
  whatsapp_verify_token?: string;
}

export interface FabricNode {
  node_id: string;
  device_id: string;
  name: string;
  device_name: string;
  device_type: string;
  channel: string;
  is_online: boolean;
  last_seen: string | number;
  capabilities: string[];
}

export interface FabricTopologyResponse {
  hub: {
    id: string;
    name: string;
    platform: string;
    protocol_version: string;
    status: string;
  };
  total_nodes: number;
  online_nodes: number;
  nodes: FabricNode[];
  active_flows: number;
  clipboard_synced_at: number;
  shared_clipboard: {
    has_content: boolean;
    source: string;
    updated_at: string;
  };
}

export interface FabricClipboardResponse {
  content: string;
  source_device_id: string;
  updated_at: string | number;
}

export interface IOSShortcutConfigResponse {
  name: string;
  description: string;
  endpoint: string;
  method: string;
  headers: Record<string, string>;
  instructions: string[];
}

async function apiBase(): Promise<string> {
  return isNative()
    ? (await runtimeApiBaseUrl()).replace(/\/$/, "")
    : "";
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const base = await apiBase();
  const res = await fetch(`${base}${path}`, {
    headers: { "Content-Type": "application/json", ...init?.headers },
    ...init,
  });

  if (!res.ok) {
    let msg = res.statusText;
    try {
      const data = await res.json();
      if (typeof data?.detail === "string") msg = data.detail;
    } catch {
      // keep fallback status text
    }
    throw new Error(msg || `Request to ${path} failed with HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const bridgesService = {
  getStatus: () => request<BridgesStatusResponse>("/api/bridges/status"),
  configureChannel: (channel: string, config: BridgeConfigPayload) =>
    request<{ success: boolean; channel: string; status: BridgesStatusResponse }>(
      `/api/bridges/${encodeURIComponent(channel)}/config`,
      { method: "POST", body: JSON.stringify(config) },
    ),
  startBridge: (channel: string) =>
    request<{ success: boolean; channel: string; started: boolean; message?: string }>(
      `/api/bridges/${encodeURIComponent(channel)}/start`,
      { method: "POST" },
    ),
  stopBridge: (channel: string) =>
    request<{ success: boolean; channel: string; stopped: boolean; message?: string }>(
      `/api/bridges/${encodeURIComponent(channel)}/stop`,
      { method: "POST" },
    ),
  pairChannel: (channel: string) =>
    request<BridgePairingResponse>(`/api/bridges/${encodeURIComponent(channel)}/pair`, { method: "POST" }),
  broadcast: (message: string, channels?: string[]) =>
    request<{ success: boolean; message: string; dispatched: Record<string, number>; results: Record<string, boolean> }>(
      "/api/bridges/broadcast",
      {
        method: "POST",
        body: JSON.stringify({ text: message, message, channels }),
      },
    ),
  cleanupStaleDevices: () =>
    request<{ removed: number }>("/api/bridges/devices/cleanup", { method: "POST" }),
  getTopology: () => request<FabricTopologyResponse>("/api/fabric/topology"),
  getClipboard: () => request<FabricClipboardResponse>("/api/fabric/clipboard"),
  setClipboard: (content: string, sourceDeviceId = "desktop") =>
    request<{ synced: boolean; length?: number }>("/api/fabric/clipboard", {
      method: "POST",
      body: JSON.stringify({ content, source_device_id: sourceDeviceId }),
    }),
  getIOSShortcutConfig: (baseUrl?: string) => {
    const q = baseUrl ? `?base_url=${encodeURIComponent(baseUrl)}` : "";
    return request<IOSShortcutConfigResponse>(`/api/ios/shortcut/config${q}`);
  },
};
