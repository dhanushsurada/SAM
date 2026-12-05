import { useCallback, useEffect, useRef, useState } from "react";
import {
  FiRefreshCw,
  FiSmartphone,
  FiXCircle,
  FiWifi,
  FiCpu,
  FiCopy,
  FiCheck,
  FiShield,
  FiSend,
  FiMessageSquare,
  FiRadio,
  FiExternalLink,
  FiClipboard,
  FiSettings,
  FiTrash2,
  FiChevronDown,
  FiChevronRight,
} from "react-icons/fi";
import { Button } from "@/components/Button";
import { Card } from "@/components/Card";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { openExternalUrl } from "@/lib/native";
import {
  connectService,
  type ConnectDevice,
  type ConnectTask,
  type PairingSession,
} from "@/services/connect";
import {
  bridgesService,
  type BridgesStatusResponse,
  type BridgePairingResponse,
  type FabricClipboardResponse,
  type ChannelStatus,
} from "@/services/bridges";

const ACTIVE_TASK_STATES = new Set(["dispatched", "queued_offline", "started", "in_progress"]);

type ChannelTab = "android" | "telegram" | "whatsapp" | "ios";

function errorText(error: unknown) {
  return error instanceof Error ? error.message : "SAM Connect request failed.";
}

function statusBadge(ch?: ChannelStatus): { label: string; cls: string } {
  if (!ch) return { label: "Offline", cls: "bg-surface text-mute border-line" };
  if (ch.status === "active" || ch.running) {
    return { label: "Active", cls: "bg-emerald-500/10 text-emerald-400 border-emerald-500/25" };
  }
  if (ch.status === "configured" || ch.configured) {
    return { label: "Ready", cls: "bg-sky-500/10 text-sky-400 border-sky-500/25" };
  }
  return { label: "Needs setup", cls: "bg-amber-500/10 text-amber-400 border-amber-500/25" };
}

function isHttpUrl(url: string | null | undefined): url is string {
  return typeof url === "string" && (url.startsWith("https://") || url.startsWith("http://"));
}

export function ConnectPage() {
  const [devices, setDevices] = useState<ConnectDevice[]>([]);
  const [pairing, setPairing] = useState<PairingSession | null>(null);
  const [tasks, setTasks] = useState<ConnectTask[]>([]);
  const [selectedDeviceForAlert, setSelectedDeviceForAlert] = useState<string>("");
  const [alertMessage, setAlertMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [revokingDevice, setRevokingDevice] = useState<ConnectDevice | null>(null);

  // Selected channel workspace
  const [activeTab, setActiveTab] = useState<ChannelTab>("android");
  const [androidMode, setAndroidMode] = useState<"wifi" | "usb">("wifi");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Bridge live state
  const [bridgeStatus, setBridgeStatus] = useState<BridgesStatusResponse | null>(null);
  const [clipboardState, setClipboardState] = useState<FabricClipboardResponse | null>(null);
  const [activeBridgePairing, setActiveBridgePairing] = useState<BridgePairingResponse | null>(null);
  const [clipboardInput, setClipboardInput] = useState("");
  const [broadcastText, setBroadcastText] = useState("");

  // Inline Config Forms
  const [showTgConfig, setShowTgConfig] = useState(false);
  const [tgToken, setTgToken] = useState("");
  const [tgUsername, setTgUsername] = useState("");
  const [showWaConfig, setShowWaConfig] = useState(false);
  const [waPhoneNumber, setWaPhoneNumber] = useState("");
  const [waPhoneId, setWaPhoneId] = useState("");
  const [waAccessToken, setWaAccessToken] = useState("");
  const [waVerifyToken, setWaVerifyToken] = useState("");
  const [showGuide, setShowGuide] = useState(false);
  const [skippedGuides, setSkippedGuides] = useState<Record<ChannelTab, boolean>>({
    android: false,
    telegram: false,
    whatsapp: false,
    ios: false,
  });

  const skipInstructions = (tab: ChannelTab) => {
    setSkippedGuides((prev) => ({ ...prev, [tab]: true }));
  };

  const reopenInstructions = (tab: ChannelTab) => {
    setSkippedGuides((prev) => ({ ...prev, [tab]: false }));
  };

  const tasksRef = useRef(tasks);
  tasksRef.current = tasks;

  const refresh = useCallback(async () => {
    try {
      const [listedRes, statusRes, clipRes, ...updatedTasks] = await Promise.allSettled([
        connectService.listDevices(),
        bridgesService.getStatus(),
        bridgesService.getClipboard(),
        ...tasksRef.current.map((t) => connectService.getTask(t.task_id).catch(() => t)),
      ]);

      if (listedRes.status === "fulfilled") {
        setDevices(listedRes.value || []);
      }

      if (statusRes.status === "fulfilled" && statusRes.value) {
        const st = statusRes.value;
        setBridgeStatus(st);
        setTgUsername((prev) => prev || st.channels?.telegram?.bot_username || "");
        setWaPhoneNumber((prev) => prev || st.channels?.whatsapp?.phone_number || "");
        setWaPhoneId((prev) => prev || st.channels?.whatsapp?.phone_number_id || "");
        setWaVerifyToken((prev) => prev || st.channels?.whatsapp?.verify_token || "");
        setError(null);
      } else if (statusRes.status === "rejected" && listedRes.status === "rejected") {
        setError("Could not reach SAM Core gateway. Ensure SAM background service is running and click Refresh.");
      }

      if (clipRes.status === "fulfilled" && clipRes.value) {
        setClipboardState(clipRes.value);
      }

      const resolvedTasks = updatedTasks
        .filter((r): r is PromiseFulfilledResult<ConnectTask> => r.status === "fulfilled")
        .map((r) => r.value);
      if (resolvedTasks.length > 0) setTasks(resolvedTasks);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  useEffect(() => {
    const interval = window.setInterval(() => {
      void refresh();
    }, 6000);
    return () => window.clearInterval(interval);
  }, [refresh]);

  const act = async (operation: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await operation();
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  };

  const copyText = (text: string, key: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1800);
  };

  const handleOpenExternal = async (url: string) => {
    try {
      await openExternalUrl(url);
    } catch (e) {
      setError(errorText(e));
    }
  };

  const startAndroidPairing = () =>
    act(async () => {
      const session = await connectService.startPairing();
      setPairing(session);
      setNotice("One-time Wi-Fi pairing key generated. Enter it in the SAM Android app.");
      await refresh();
    });

  const pairChannel = (channel: "telegram" | "whatsapp" | "apple_ios") =>
    act(async () => {
      const resp = await bridgesService.pairChannel(channel);
      setActiveBridgePairing(resp);
      setNotice(resp.instructions || `Generated pairing code for ${channel}.`);
      await refresh();
    });

  const toggleBridge = (channel: "telegram" | "whatsapp", running: boolean) =>
    act(async () => {
      if (running) {
        await bridgesService.stopBridge(channel);
        setNotice(`Paused ${channel} bridge.`);
      } else {
        await bridgesService.startBridge(channel);
        setNotice(`Activated ${channel} bridge.`);
      }
      await refresh();
    });

  const saveTelegramConfig = () =>
    act(async () => {
      await bridgesService.configureChannel("telegram", {
        ...(tgToken.trim() ? { telegram_bot_token: tgToken.trim() } : {}),
        telegram_bot_username: tgUsername.trim().replace(/^@/, ""),
      });
      setTgToken("");
      setShowTgConfig(false);
      setNotice("Telegram bot settings saved.");
      await refresh();
    });

  const saveWhatsappConfig = () =>
    act(async () => {
      await bridgesService.configureChannel("whatsapp", {
        whatsapp_phone_number: waPhoneNumber.trim(),
        whatsapp_phone_number_id: waPhoneId.trim(),
        whatsapp_verify_token: waVerifyToken.trim(),
        ...(waAccessToken.trim() ? { whatsapp_access_token: waAccessToken.trim() } : {}),
      });
      setWaAccessToken("");
      setShowWaConfig(false);
      setNotice("WhatsApp settings saved.");
      await refresh();
    });

  const syncClipboard = () => {
    if (!clipboardInput.trim()) return;
    void act(async () => {
      await bridgesService.setClipboard(clipboardInput.trim(), "desktop");
      setClipboardInput("");
      setNotice("Copied text to cross-device shared clipboard.");
      await refresh();
    });
  };

  const dispatchBroadcast = () => {
    if (!broadcastText.trim()) return;
    void act(async () => {
      const res = await bridgesService.broadcast(broadcastText.trim());
      setBroadcastText("");
      const total = Object.values(res.dispatched || {}).reduce((a, b) => a + b, 0);
      setNotice(
        total > 0
          ? `Sent announcement to ${total} paired endpoint(s).`
          : "No active Telegram or WhatsApp paired targets to receive broadcast.",
      );
    });
  };

  const sendAlertToDevice = () => {
    if (!selectedDeviceForAlert || !alertMessage.trim()) return;
    void act(async () => {
      const task = await connectService.createNotificationTask(
        selectedDeviceForAlert,
        "SAM",
        alertMessage.trim(),
      );
      setTasks((prev) => [task, ...prev.filter((t) => t.task_id !== task.task_id)].slice(0, 8));
      setAlertMessage("");
      setSelectedDeviceForAlert("");
      setNotice("Notification sent to device.");
    });
  };

  const revokeDevice = (device: ConnectDevice) =>
    act(async () => {
      await connectService.revokeDevice(device.id);
      setRevokingDevice(null);
      setNotice(`Revoked ${device.device_name || device.external_id}.`);
      await refresh();
    });

  const cleanupStale = () =>
    act(async () => {
      const res = await bridgesService.cleanupStaleDevices();
      setNotice(`Removed ${res.removed} expired/revoked device record(s).`);
      await refresh();
    });

  const cancelTask = (taskId: string) =>
    act(async () => {
      await connectService.cancelTask(taskId);
      await refresh();
    });

  const trustedDevices = devices.filter((d) => d.status === "trusted");
  const staleCount = devices.filter((d) => d.status !== "trusted").length;

  const tgChannel = bridgeStatus?.channels?.telegram;
  const waChannel = bridgeStatus?.channels?.whatsapp;
  const iosChannel = bridgeStatus?.channels?.apple_ios;
  const androidChannel = bridgeStatus?.channels?.android;
  const lanHost = bridgeStatus?.lan_ip ? `http://${bridgeStatus.lan_ip}:${bridgeStatus.api_port || 8420}` : "http://127.0.0.1:8420";

  const channelCards: Array<{
    id: ChannelTab;
    title: string;
    subtitle: string;
    icon: typeof FiSmartphone;
    accent: string;
    ch?: ChannelStatus;
    count: number;
  }> = [
    {
      id: "android",
      title: "Android & USB",
      subtitle: "Local Wi-Fi or ADB",
      icon: FiSmartphone,
      accent: "text-blue-400",
      ch: androidChannel,
      count: androidChannel?.devices_count ?? trustedDevices.filter((d) => d.channel === "direct").length,
    },
    {
      id: "telegram",
      title: "Telegram",
      subtitle: tgChannel?.bot_username ? `@${tgChannel.bot_username}` : "Bot remote control",
      icon: FiSend,
      accent: "text-sky-400",
      ch: tgChannel,
      count: tgChannel?.devices_count ?? trustedDevices.filter((d) => d.channel === "telegram").length,
    },
    {
      id: "whatsapp",
      title: "WhatsApp",
      subtitle: "Cloud API bridge",
      icon: FiMessageSquare,
      accent: "text-emerald-400",
      ch: waChannel,
      count: waChannel?.devices_count ?? trustedDevices.filter((d) => d.channel === "whatsapp").length,
    },
    {
      id: "ios",
      title: "iPhone & Siri",
      subtitle: "Apple Shortcuts",
      icon: FiRadio,
      accent: "text-pink-400",
      ch: iosChannel,
      count: iosChannel?.devices_count ?? 0,
    },
  ];

  return (
    <div className="mx-auto max-w-4xl space-y-5 pb-12">
      {/* Compact Header */}
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-ink">Connect &amp; Bridges</h1>
          <p className="text-xs text-mute">
            Pair your phone or messaging apps to send commands to SAM remotely.
          </p>
        </div>

        <div className="flex items-center gap-2 text-xs">
          <span className="rounded-md border border-line/70 bg-surface px-2.5 py-1 font-mono text-[11px] text-mute">
            LAN: <strong className="text-ink">{lanHost.replace("http://", "")}</strong>
          </span>
          <Button variant="ghost" size="sm" onClick={() => void refresh()} loading={loading || busy}>
            <FiRefreshCw size={13} /> Refresh
          </Button>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-danger/30 bg-danger/10 p-3 text-xs text-danger flex items-center justify-between gap-3">
          <span>{error}</span>
          <Button variant="secondary" size="sm" onClick={() => void refresh()}>
            Retry
          </Button>
        </div>
      )}

      {notice && (
        <div className="rounded-lg border border-emerald-500/25 bg-emerald-500/10 p-3 text-xs text-emerald-400">
          {notice}
        </div>
      )}

      {/* Step 1: 4 Simple Channel Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-2.5">
        {channelCards.map((item) => {
          const Icon = item.icon;
          const badge = statusBadge(item.ch);
          const selected = activeTab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => {
                setActiveTab(item.id);
                setShowGuide(false);
              }}
              className={`flex flex-col justify-between gap-2 rounded-xl border p-3 text-left transition-all cursor-pointer ${
                selected
                  ? "border-ember/60 bg-surface ring-1 ring-ember/25 shadow-sm"
                  : "border-line/70 bg-surface/50 hover:border-line hover:bg-surface"
              }`}
            >
              <div className="flex items-center justify-between w-full">
                <Icon size={16} className={item.accent} />
                <span className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${badge.cls}`}>
                  {badge.label}
                </span>
              </div>
              <div>
                <p className="text-xs font-semibold text-ink">{item.title}</p>
                <p className="text-[11px] text-mute truncate">
                  {item.count > 0 ? `${item.count} paired · ` : ""}
                  {item.subtitle}
                </p>
              </div>
            </button>
          );
        })}
      </div>

      {/* Step 2: Focused Active Channel Workspace */}
      {activeTab === "android" && (
        <Card className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line/40 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-ink flex items-center gap-2">
                <FiSmartphone className="text-blue-400" /> Pair Android Companion App
              </h2>
              <p className="text-xs text-mute mt-0.5">
                Connect over your local Wi-Fi network, or plug in a USB cable to bypass Wi-Fi firewalls.
              </p>
            </div>

            <div className="flex items-center gap-1 rounded-lg bg-void/60 p-0.5 border border-line/60 text-xs">
              <button
                type="button"
                onClick={() => setAndroidMode("wifi")}
                className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium cursor-pointer ${
                  androidMode === "wifi" ? "bg-surface text-ink" : "text-mute hover:text-ink"
                }`}
              >
                <FiWifi size={12} /> Wi-Fi
              </button>
              <button
                type="button"
                onClick={() => setAndroidMode("usb")}
                className={`flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium cursor-pointer ${
                  androidMode === "usb" ? "bg-surface text-ink" : "text-mute hover:text-ink"
                }`}
              >
                <FiCpu size={12} /> USB Cable
              </button>
            </div>
          </div>

          {!skippedGuides.android ? (
            <div className="rounded-lg border border-ember/25 bg-ember/5 p-3.5 space-y-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-ink">Android Setup Instructions</span>
                <button
                  type="button"
                  onClick={() => skipInstructions("android")}
                  className="rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] font-medium text-mute hover:text-ink transition-colors cursor-pointer"
                >
                  Skip instructions →
                </button>
              </div>
              <ol className="list-decimal list-inside space-y-1.5 text-[11px] text-mute leading-relaxed">
                <li>Install and open the <strong>SAM Companion</strong> app on your Android device.</li>
                <li>Connect your phone and Mac to the same Wi-Fi (or switch to the <strong>USB Cable</strong> tab above and run the <code>adb reverse</code> command).</li>
                <li>Click <strong>Generate Pairing Key</strong> below and enter the Server URL and one-time Token in the Android app.</li>
              </ol>
            </div>
          ) : (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => reopenInstructions("android")}
                className="text-[11px] text-ember-text hover:underline cursor-pointer"
              >
                Show setup instructions
              </button>
            </div>
          )}

          {androidMode === "wifi" ? (
            <div className="space-y-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-void/40 p-3">
                <div>
                  <p className="font-medium text-ink">Step 1: Generate a one-time pairing code</p>
                  <p className="text-[11px] text-mute">Ensure your phone and Mac are on the same Wi-Fi network.</p>
                </div>
                <Button variant="primary" size="sm" onClick={startAndroidPairing} loading={busy}>
                  Generate Pairing Key
                </Button>
              </div>

              {pairing && (
                <div className="rounded-lg border border-ember/30 bg-surface p-3.5 space-y-2.5">
                  <div className="flex items-center justify-between text-[11px] text-mute">
                    <span className="font-semibold text-ink">Ready to pair</span>
                    <span className="font-mono">Expires in ~10 mins</span>
                  </div>
                  <div className="grid gap-2 sm:grid-cols-2 font-mono text-xs">
                    <div className="flex items-center justify-between rounded-md border border-line bg-void/60 px-2.5 py-2">
                      <span className="text-mute">Server:</span>
                      <div className="flex items-center gap-1.5">
                        <code className="text-ink font-semibold">http://{pairing.host}:{pairing.port}</code>
                        <button
                          type="button"
                          onClick={() => copyText(`http://${pairing.host}:${pairing.port}`, "android-host")}
                          className="p-1 text-mute hover:text-ink"
                          title="Copy server URL"
                        >
                          {copiedKey === "android-host" ? <FiCheck size={12} className="text-success" /> : <FiCopy size={12} />}
                        </button>
                      </div>
                    </div>

                    <div className="flex items-center justify-between rounded-md border border-line bg-void/60 px-2.5 py-2">
                      <span className="text-mute">Token:</span>
                      <div className="flex items-center gap-1.5 min-w-0">
                        <code className="text-ember-text font-bold truncate">{pairing.token}</code>
                        <button
                          type="button"
                          onClick={() => copyText(pairing.token, "android-token")}
                          className="p-1 text-mute hover:text-ink shrink-0"
                          title="Copy pairing token"
                        >
                          {copiedKey === "android-token" ? <FiCheck size={12} className="text-success" /> : <FiCopy size={12} />}
                        </button>
                      </div>
                    </div>
                  </div>
                  <p className="text-[11px] text-mute">
                    In the SAM Android app, tap <strong>Pair New PC</strong> and enter the server address and token above.
                  </p>
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-3 text-xs">
              <div className="rounded-lg border border-line bg-void/40 p-3 space-y-2.5">
                <p className="font-medium text-ink">3-Step USB Connection (works without Wi-Fi)</p>
                <ol className="list-decimal list-inside space-y-2 text-mute text-[11px]">
                  <li>Connect your phone via USB with <strong>USB Debugging</strong> enabled in Developer Options.</li>
                  <li>
                    Run this command in Mac Terminal:
                    <div className="mt-1 flex items-center justify-between rounded border border-line bg-surface px-2.5 py-1.5 font-mono">
                      <code className="text-ink">adb reverse tcp:{bridgeStatus?.api_port || 8420} tcp:{bridgeStatus?.api_port || 8420}</code>
                      <button
                        type="button"
                        onClick={() => copyText(`adb reverse tcp:${bridgeStatus?.api_port || 8420} tcp:${bridgeStatus?.api_port || 8420}`, "adb-cmd")}
                        className="text-mute hover:text-ink p-1"
                      >
                        {copiedKey === "adb-cmd" ? <FiCheck size={12} className="text-success" /> : <FiCopy size={12} />}
                      </button>
                    </div>
                  </li>
                  <li>
                    In the SAM Android app, connect to <code className="text-ink font-semibold">http://127.0.0.1:{bridgeStatus?.api_port || 8420}</code> using a pairing key from the Wi-Fi tab.
                  </li>
                </ol>
              </div>
            </div>
          )}
        </Card>
      )}

      {activeTab === "telegram" && (
        <Card className="space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line/40 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-ink flex items-center gap-2">
                <FiSend className="text-sky-400" /> Telegram Remote Bot
              </h2>
              <p className="text-xs text-mute mt-0.5">
                Control SAM anywhere over Telegram with zero port forwarding or local Wi-Fi required.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setShowTgConfig((v) => !v);
                  reopenInstructions("telegram");
                }}
              >
                <FiSettings size={13} /> {tgChannel?.configured ? "Edit Bot" : "Setup Bot"}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => toggleBridge("telegram", Boolean(tgChannel?.running))}
                loading={busy}
                disabled={!tgChannel?.configured && !tgChannel?.running}
              >
                {tgChannel?.running ? "Pause Bot" : "Activate Bot"}
              </Button>
              <Button variant="primary" size="sm" onClick={() => pairChannel("telegram")} loading={busy}>
                Pair Chat
              </Button>
            </div>
          </div>

          {/* Step-by-Step Telegram Bot Instructions (always shown by default on setup, with Skip) */}
          {!skippedGuides.telegram ? (
            <div className="rounded-lg border border-sky-500/25 bg-sky-500/5 p-3.5 space-y-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-ink">Step-by-Step Telegram Bot Setup</span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void handleOpenExternal("https://t.me/BotFather")}
                  >
                    Open @BotFather <FiExternalLink size={11} />
                  </Button>
                  <button
                    type="button"
                    onClick={() => skipInstructions("telegram")}
                    className="rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] font-medium text-mute hover:text-ink transition-colors cursor-pointer"
                  >
                    Skip instructions →
                  </button>
                </div>
              </div>
              <ol className="list-decimal list-inside space-y-1.5 text-[11px] text-mute leading-relaxed">
                <li>Open Telegram, start a chat with <strong>@BotFather</strong>, and send the command <code>/newbot</code>.</li>
                <li>Pick a display name (e.g. <em>My SAM</em>) and a unique username ending in <code>bot</code> (e.g. <code>my_sam_remote_bot</code>).</li>
                <li>@BotFather will reply with an HTTP API token (looks like <code>123456789:AAF...</code>). Paste both the <strong>Bot Token</strong> and <strong>Bot Username</strong> below and click <strong>Save Bot Config</strong>.</li>
                <li>Click <strong>Activate Bot</strong> above, then click <strong>Pair Chat</strong> and send the generated <code>/start ...</code> command to your bot in Telegram to trust your account.</li>
              </ol>
            </div>
          ) : (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => reopenInstructions("telegram")}
                className="text-[11px] text-ember-text hover:underline cursor-pointer"
              >
                Show setup instructions
              </button>
            </div>
          )}

          {/* Inline Telegram Setup Form */}
          {(showTgConfig || !tgChannel?.configured) && (
            <div className="rounded-lg border border-line bg-void/40 p-3.5 space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-ink">Bot Credentials (from @BotFather)</span>
                {!tgChannel?.configured && (
                  <span className="text-[11px] text-amber-400">Token required to start bot</span>
                )}
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2">
                <div>
                  <label className="block text-[11px] text-mute mb-1">Bot Token</label>
                  <input
                    type="password"
                    value={tgToken}
                    onChange={(e) => setTgToken(e.target.value)}
                    placeholder={tgChannel?.has_token ? "Saved (leave blank to keep)" : "123456:ABC-DEF..."}
                    className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs text-ink focus:border-ember focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-mute mb-1">Bot Username (without @)</label>
                  <input
                    type="text"
                    value={tgUsername}
                    onChange={(e) => setTgUsername(e.target.value)}
                    placeholder="MySamAssistantBot"
                    className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs text-ink focus:border-ember focus:outline-none"
                  />
                </div>
              </div>
              <div className="flex items-center justify-between gap-2">
                <p className="text-[11px] text-mute">
                  In Telegram, message <strong>@BotFather</strong> with <code>/newbot</code> to create your free bot.
                </p>
                <Button variant="primary" size="sm" onClick={saveTelegramConfig} loading={busy}>
                  Save Bot Config
                </Button>
              </div>
            </div>
          )}

          {/* Active Telegram Pairing Code */}
          {activeBridgePairing?.channel === "telegram" && (
            <div className="rounded-lg border border-sky-500/30 bg-surface p-3.5 space-y-2.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-ink">Telegram Pairing Code</span>
                <span className="text-[11px] font-mono text-mute">Expires in ~10 mins</span>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-line bg-void/50 px-3 py-2 font-mono">
                <code className="text-ember-text font-bold">/start {activeBridgePairing.token}</code>
                <button
                  type="button"
                  onClick={() => copyText(`/start ${activeBridgePairing.token || ""}`, "tg-start")}
                  className="inline-flex items-center gap-1 text-[11px] text-mute hover:text-ink cursor-pointer"
                >
                  {copiedKey === "tg-start" ? <FiCheck size={12} className="text-success" /> : <FiCopy size={12} />}
                  Copy command
                </button>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-mute">
                <span>
                  {activeBridgePairing.instructions}
                </span>
                {isHttpUrl(activeBridgePairing.deep_link) && (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void handleOpenExternal(activeBridgePairing.deep_link!)}
                  >
                    Open in Telegram <FiExternalLink size={12} />
                  </Button>
                )}
              </div>
            </div>
          )}

          <button
            type="button"
            onClick={() => setShowGuide((v) => !v)}
            className="flex items-center gap-1.5 text-[11px] text-mute hover:text-ink transition-colors cursor-pointer"
          >
            {showGuide ? <FiChevronDown size={12} /> : <FiChevronRight size={12} />}
            <span>Example commands &amp; how it works</span>
          </button>

          {showGuide && (
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] text-mute border-t border-line/40 pt-3">
              <button
                type="button"
                onClick={() => copyText("Give me my morning briefing", "tg-cmd-1")}
                className="flex items-center justify-between rounded border border-line bg-void/40 p-2 text-left hover:text-ink cursor-pointer"
              >
                <code>&quot;Give me my morning briefing&quot;</code>
                <FiCopy size={11} />
              </button>
              <button
                type="button"
                onClick={() => copyText("Take a screenshot of my Mac screen", "tg-cmd-2")}
                className="flex items-center justify-between rounded border border-line bg-void/40 p-2 text-left hover:text-ink cursor-pointer"
              >
                <code>&quot;Take a screenshot of my Mac screen&quot;</code>
                <FiCopy size={11} />
              </button>
            </div>
          )}
        </Card>
      )}

      {activeTab === "whatsapp" && (
        <Card className="space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line/40 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-ink flex items-center gap-2">
                <FiMessageSquare className="text-emerald-400" /> WhatsApp Cloud Bridge
              </h2>
              <p className="text-xs text-mute mt-0.5">
                Message SAM on WhatsApp to trigger actions and receive responses from your Mac.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setShowWaConfig((v) => !v);
                  reopenInstructions("whatsapp");
                }}
              >
                <FiSettings size={13} /> {waChannel?.configured ? "Edit Config" : "Setup Webhook"}
              </Button>
              <Button
                variant="secondary"
                size="sm"
                onClick={() => toggleBridge("whatsapp", Boolean(waChannel?.running))}
                loading={busy}
              >
                {waChannel?.running ? "Pause Bridge" : "Activate Bridge"}
              </Button>
              <Button variant="primary" size="sm" onClick={() => pairChannel("whatsapp")} loading={busy}>
                Pair Number
              </Button>
            </div>
          </div>

          {/* Step-by-Step WhatsApp Cloud Setup Instructions (always shown by default on setup, with Skip) */}
          {!skippedGuides.whatsapp ? (
            <div className="rounded-lg border border-emerald-500/25 bg-emerald-500/5 p-3.5 space-y-2.5 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-ink">Step-by-Step WhatsApp Cloud API Setup</span>
                <div className="flex items-center gap-2">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void handleOpenExternal("https://developers.facebook.com/apps/")}
                  >
                    Meta Developers <FiExternalLink size={11} />
                  </Button>
                  <button
                    type="button"
                    onClick={() => skipInstructions("whatsapp")}
                    className="rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] font-medium text-mute hover:text-ink transition-colors cursor-pointer"
                  >
                    Skip instructions →
                  </button>
                </div>
              </div>
              <ol className="list-decimal list-inside space-y-1.5 text-[11px] text-mute leading-relaxed">
                <li>Create a <strong>Business</strong> app in Meta for Developers and add the <strong>WhatsApp</strong> product.</li>
                <li>In <strong>WhatsApp → API Setup</strong>, copy your <strong>Phone Number ID</strong>, sender number, and generate a <strong>System User Access Token</strong>.</li>
                <li>In <strong>WhatsApp → Configuration → Webhook</strong>, set Callback URL to your SAM webhook endpoint (use a public HTTPS tunnel such as Cloudflare Tunnel or ngrok pointing to port <code>{bridgeStatus?.api_port || 8420}</code> for Meta Cloud delivery), enter your <strong>Verify Token</strong>, and subscribe to the <code>messages</code> webhook field.</li>
                <li>Enter the credentials below, save, click <strong>Activate Bridge</strong>, then click <strong>Pair Number</strong> to authorize your personal WhatsApp number.</li>
              </ol>
            </div>
          ) : (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => reopenInstructions("whatsapp")}
                className="text-[11px] text-ember-text hover:underline cursor-pointer"
              >
                Show setup instructions
              </button>
            </div>
          )}

          {/* Webhook URL Box */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-void/40 px-3 py-2 text-xs">
            <div className="min-w-0">
              <span className="text-[11px] text-mute block">Webhook Callback URL:</span>
              <code className="font-mono text-ink truncate block">
                {waChannel?.webhook_url || `${lanHost}/api/bridges/whatsapp/webhook`}
              </code>
            </div>
            <button
              type="button"
              onClick={() => copyText(waChannel?.webhook_url || `${lanHost}/api/bridges/whatsapp/webhook`, "wa-wh")}
              className="inline-flex items-center gap-1 rounded-md border border-line bg-surface px-2 py-1 text-[11px] text-mute hover:text-ink cursor-pointer"
            >
              {copiedKey === "wa-wh" ? <FiCheck size={12} className="text-success" /> : <FiCopy size={12} />}
              Copy URL
            </button>
          </div>

          {/* Inline WhatsApp Config Form */}
          {(showWaConfig || !waChannel?.configured) && (
            <div className="rounded-lg border border-line bg-void/40 p-3.5 space-y-3 text-xs">
              <span className="font-semibold text-ink block">Meta Cloud API Configuration</span>
              <div className="grid gap-2.5 sm:grid-cols-2">
                <div>
                  <label className="block text-[11px] text-mute mb-1">Bot WhatsApp Number</label>
                  <input
                    type="text"
                    value={waPhoneNumber}
                    onChange={(e) => setWaPhoneNumber(e.target.value)}
                    placeholder="+15551234567"
                    className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs text-ink focus:border-ember focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-mute mb-1">Phone Number ID</label>
                  <input
                    type="text"
                    value={waPhoneId}
                    onChange={(e) => setWaPhoneId(e.target.value)}
                    placeholder="Meta Phone Number ID"
                    className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs text-ink focus:border-ember focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-mute mb-1">System User Access Token</label>
                  <input
                    type="password"
                    value={waAccessToken}
                    onChange={(e) => setWaAccessToken(e.target.value)}
                    placeholder={waChannel?.has_access_token ? "Saved (leave blank to keep)" : "EAAG..."}
                    className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs text-ink focus:border-ember focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-mute mb-1">Webhook Verify Token</label>
                  <input
                    type="text"
                    value={waVerifyToken}
                    onChange={(e) => setWaVerifyToken(e.target.value)}
                    placeholder="sam_whatsapp_verify_token"
                    className="w-full rounded-md border border-line bg-surface px-2.5 py-1.5 text-xs text-ink focus:border-ember focus:outline-none"
                  />
                </div>
              </div>
              <div className="flex justify-end">
                <Button variant="primary" size="sm" onClick={saveWhatsappConfig} loading={busy}>
                  Save WhatsApp Config
                </Button>
              </div>
            </div>
          )}

          {/* Active WhatsApp Pairing Card */}
          {activeBridgePairing?.channel === "whatsapp" && (
            <div className="rounded-lg border border-emerald-500/30 bg-surface p-3.5 space-y-2.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-ink">WhatsApp Pairing Code</span>
                <span className="text-[11px] font-mono text-mute">Expires in ~10 mins</span>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-line bg-void/50 px-3 py-2 font-mono">
                <code className="text-ember-text font-bold">/start {activeBridgePairing.token}</code>
                <button
                  type="button"
                  onClick={() => copyText(`/start ${activeBridgePairing.token || ""}`, "wa-start")}
                  className="inline-flex items-center gap-1 text-[11px] text-mute hover:text-ink cursor-pointer"
                >
                  {copiedKey === "wa-start" ? <FiCheck size={12} className="text-success" /> : <FiCopy size={12} />}
                  Copy command
                </button>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-mute">
                <span>{activeBridgePairing.instructions}</span>
                {isHttpUrl(activeBridgePairing.deep_link) && (
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => void handleOpenExternal(activeBridgePairing.deep_link!)}
                  >
                    Open in WhatsApp <FiExternalLink size={12} />
                  </Button>
                )}
              </div>
            </div>
          )}
        </Card>
      )}

      {activeTab === "ios" && (
        <Card className="space-y-4">
          <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line/40 pb-3">
            <div>
              <h2 className="text-sm font-semibold text-ink flex items-center gap-2">
                <FiRadio className="text-pink-400" /> Apple iPhone &amp; Siri Shortcuts
              </h2>
              <p className="text-xs text-mute mt-0.5">
                Trigger SAM via &quot;Hey Siri&quot; or your iPhone Action Button over your local Wi-Fi.
              </p>
            </div>
            <Button variant="primary" size="sm" onClick={() => pairChannel("apple_ios")} loading={busy}>
              Generate Shortcut Config
            </Button>
          </div>

          {!skippedGuides.ios ? (
            <div className="rounded-lg border border-pink-500/25 bg-pink-500/5 p-3.5 space-y-2.5 text-xs">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-ink">Step-by-Step iPhone &amp; Siri Shortcut Setup</span>
                <button
                  type="button"
                  onClick={() => skipInstructions("ios")}
                  className="rounded-md border border-line bg-surface px-2.5 py-1 text-[11px] font-medium text-mute hover:text-ink transition-colors cursor-pointer"
                >
                  Skip instructions →
                </button>
              </div>
              <ol className="list-decimal list-inside space-y-1.5 text-[11px] text-mute leading-relaxed">
                <li>Make sure your iPhone and Mac are on the same local Wi-Fi network.</li>
                <li>Click <strong>Generate Shortcut Config</strong> above to generate the full step-by-step Shortcut JSON payload.</li>
                <li>In Apple&apos;s <strong>Shortcuts</strong> app on your iPhone, add <em>Ask for Input</em> → <em>Get Contents of URL (POST JSON)</em> targeting the URL below → <em>Get Dictionary Value (spoken_text)</em> → <em>Speak Text</em>.</li>
              </ol>
            </div>
          ) : (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => reopenInstructions("ios")}
                className="text-[11px] text-ember-text hover:underline cursor-pointer"
              >
                Show setup instructions
              </button>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-void/40 px-3 py-2 text-xs">
            <div className="min-w-0">
              <span className="text-[11px] text-mute block">Shortcut API Endpoint (POST JSON):</span>
              <code className="font-mono text-ink truncate block">
                {iosChannel?.siri_endpoint || `${lanHost}/api/ios/shortcut`}
              </code>
            </div>
            <button
              type="button"
              onClick={() => copyText(iosChannel?.siri_endpoint || `${lanHost}/api/ios/shortcut`, "ios-url")}
              className="inline-flex items-center gap-1 rounded-md border border-line bg-surface px-2 py-1 text-[11px] text-mute hover:text-ink cursor-pointer"
            >
              {copiedKey === "ios-url" ? <FiCheck size={12} className="text-success" /> : <FiCopy size={12} />}
              Copy URL
            </button>
          </div>

          {activeBridgePairing?.channel === "apple_ios" && activeBridgePairing.shortcut_def && (
            <div className="rounded-lg border border-pink-500/30 bg-surface p-3.5 space-y-2.5 text-xs">
              <div className="flex items-center justify-between border-b border-line/40 pb-2">
                <span className="font-semibold text-ink">Ready for Apple Shortcuts App</span>
                <button
                  type="button"
                  onClick={() => copyText(String(activeBridgePairing.shortcut_def?.endpoint || ""), "ios-ep")}
                  className="inline-flex items-center gap-1 text-[11px] text-ember-text hover:underline cursor-pointer"
                >
                  {copiedKey === "ios-ep" ? <FiCheck size={11} /> : <FiCopy size={11} />} Copy Endpoint
                </button>
              </div>
              <ol className="list-decimal list-inside space-y-1 text-[11px] text-mute">
                {Array.isArray(activeBridgePairing.shortcut_def.instructions) &&
                  activeBridgePairing.shortcut_def.instructions.map((step, idx) => (
                    <li key={idx}>{step}</li>
                  ))}
              </ol>
            </div>
          )}
        </Card>
      )}

      {/* Step 3: Paired Devices + Shared Clipboard / Broadcast */}
      <div className="grid gap-4 grid-cols-1 md:grid-cols-2">
        {/* Paired Devices Card */}
        <Card className="space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-ink flex items-center gap-2">
              <FiShield className="text-ember" /> Paired Devices ({trustedDevices.length})
            </h2>
            {staleCount > 0 && (
              <button
                type="button"
                onClick={cleanupStale}
                className="inline-flex items-center gap-1 text-[11px] text-mute hover:text-danger transition-colors cursor-pointer"
                title="Remove expired pairing tokens and revoked entries"
              >
                <FiTrash2 size={11} /> Clean {staleCount} stale
              </button>
            )}
          </div>

          {trustedDevices.length === 0 ? (
            <p className="rounded-lg border border-dashed border-line py-6 text-center text-xs text-mute">
              No devices paired yet. Pick any channel above to pair a phone or chat.
            </p>
          ) : (
            <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
              {trustedDevices.map((device) => (
                <div
                  key={device.id}
                  className="rounded-lg border border-line/60 bg-void/40 p-2.5 text-xs space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <p className="font-medium text-ink truncate">
                        {device.device_name || device.external_id}
                      </p>
                      <p className="text-[11px] text-mute font-mono truncate">
                        {device.platform || device.channel}
                        {device.connection_state && device.connection_state !== "n/a" ? ` · ${device.connection_state}` : ""}
                      </p>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      {device.channel === "direct" && (
                        <button
                          type="button"
                          onClick={() =>
                            setSelectedDeviceForAlert((cur) =>
                              cur === device.external_id ? "" : device.external_id,
                            )
                          }
                          className="rounded border border-line bg-surface px-2 py-1 text-[11px] text-mute hover:text-ink cursor-pointer"
                        >
                          Notify
                        </button>
                      )}
                      <button
                        type="button"
                        onClick={() => setRevokingDevice(device)}
                        className="rounded border border-danger/30 px-2 py-1 text-[11px] text-danger hover:bg-danger/10 cursor-pointer"
                      >
                        Revoke
                      </button>
                    </div>
                  </div>

                  {selectedDeviceForAlert === device.external_id && (
                    <div className="flex gap-1.5 pt-1 border-t border-line/40">
                      <input
                        type="text"
                        value={alertMessage}
                        onChange={(e) => setAlertMessage(e.target.value)}
                        onKeyDown={(e) => e.key === "Enter" && sendAlertToDevice()}
                        placeholder="Send alert to phone..."
                        className="flex-1 rounded border border-line bg-surface px-2 py-1 text-xs text-ink focus:outline-none"
                      />
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={sendAlertToDevice}
                        loading={busy}
                        disabled={!alertMessage.trim()}
                      >
                        Send
                      </Button>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </Card>

        {/* Shared Clipboard & Broadcast Card */}
        <Card className="space-y-4">
          <div className="space-y-2.5">
            <h2 className="text-sm font-semibold text-ink flex items-center gap-2">
              <FiClipboard className="text-blue-400" /> Shared Clipboard
            </h2>
            {clipboardState?.content ? (
              <div className="flex items-center justify-between gap-2 rounded-lg border border-line bg-void/40 px-2.5 py-2 text-xs">
                <span className="truncate text-ink">{clipboardState.content}</span>
                <button
                  type="button"
                  onClick={() => copyText(clipboardState.content, "shared-clip")}
                  className="shrink-0 inline-flex items-center gap-1 text-[11px] text-ember-text hover:underline cursor-pointer"
                >
                  {copiedKey === "shared-clip" ? <FiCheck size={11} /> : <FiCopy size={11} />}
                  Copy
                </button>
              </div>
            ) : (
              <p className="text-xs text-mute">Share links or text across paired devices.</p>
            )}
            <div className="flex gap-2">
              <input
                type="text"
                className="flex-1 rounded-md border border-line bg-void/60 px-2.5 py-1.5 text-xs text-ink focus:border-ember focus:outline-none"
                placeholder="Paste text or link to sync..."
                value={clipboardInput}
                onChange={(e) => setClipboardInput(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && syncClipboard()}
              />
              <Button
                variant="secondary"
                size="sm"
                onClick={syncClipboard}
                loading={busy}
                disabled={!clipboardInput.trim()}
              >
                Sync
              </Button>
            </div>
          </div>

          <div className="border-t border-line/40 pt-3 space-y-2">
            <h3 className="text-xs font-semibold text-ink">Broadcast to Messaging Bridges</h3>
            <div className="flex gap-2">
              <input
                type="text"
                className="flex-1 rounded-md border border-line bg-void/60 px-2.5 py-1.5 text-xs text-ink focus:border-ember focus:outline-none"
                placeholder="Send message to Telegram / WhatsApp..."
                value={broadcastText}
                onChange={(e) => setBroadcastText(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && dispatchBroadcast()}
              />
              <Button
                variant="primary"
                size="sm"
                onClick={dispatchBroadcast}
                loading={busy}
                disabled={!broadcastText.trim()}
              >
                Send
              </Button>
            </div>
          </div>
        </Card>
      </div>

      {tasks.length > 0 && (
        <Card className="space-y-2.5">
          <h2 className="text-xs font-semibold text-mute uppercase tracking-wider">Recent Device Alerts</h2>
          <div className="space-y-1.5">
            {tasks.map((task) => (
              <div key={task.task_id} className="flex items-center justify-between gap-2 border-t border-line/40 pt-2 text-xs">
                <div className="min-w-0">
                  <span className="font-medium text-ink">{task.status}</span>
                  <span className="text-mute"> · {task.last_message || task.error || task.action}</span>
                </div>
                {ACTIVE_TASK_STATES.has(task.status) && (
                  <Button variant="ghost" size="sm" onClick={() => void cancelTask(task.task_id)}>
                    <FiXCircle size={13} /> Cancel
                  </Button>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      <ConfirmDialog
        open={revokingDevice !== null}
        title="Revoke device trust?"
        description={`SAM will reject future requests from ${
          revokingDevice?.device_name || revokingDevice?.external_id || "this device"
        }. You can re-pair at any time.`}
        confirmLabel="Revoke trust"
        confirming={busy}
        onConfirm={() => {
          if (revokingDevice) void revokeDevice(revokingDevice);
        }}
        onCancel={() => setRevokingDevice(null)}
      />
    </div>
  );
}
