import { useCallback, useEffect, useState } from "react";
import { FiAlertTriangle, FiExternalLink, FiRefreshCw } from "react-icons/fi";
import { PageHeader } from "@/components/PageHeader";
import { ModeBadge } from "@/components/ModeBadge";
import { Button } from "@/components/Button";
import {
  getCorePermissions,
  type CorePermissionsReport,
  type MacOsPermissionState,
} from "@/api/client";
import {
  isNative,
  notificationPermissionState,
  openMacosPrivacyPane,
  requestNotificationPermission,
  type MacosPrivacyPane,
  type PermissionStatus,
} from "@/lib/native";

interface CorePermissionRow {
  key: "screen_recording" | "accessibility" | "automation" | "microphone";
  name: string;
  owner: string;
  why: string;
  pane: MacosPrivacyPane;
}

const CORE_PERMISSIONS: CorePermissionRow[] = [
  {
    key: "screen_recording",
    name: "Screen & System Audio Recording",
    owner: "SAM Core — Vision & Screenshots",
    why: "Lets SAM read screen content or save screenshots when requested.",
    pane: "screen",
  },
  {
    key: "accessibility",
    name: "Accessibility",
    owner: "SAM Core — UI Control",
    why: "Lets SAM click, type, and interact with windows on your behalf.",
    pane: "accessibility",
  },
  {
    key: "automation",
    name: "Automation (Apple Events)",
    owner: "SAM Core — Chrome, Safari & App Scripting",
    why: "Lets SAM read open browser tabs and switch apps without taking screenshots.",
    pane: "automation",
  },
  {
    key: "microphone",
    name: "Microphone",
    owner: "SAM Core — Voice & Wake Word",
    why: "Lets SAM hear its wake word and transcribe spoken commands.",
    pane: "microphone",
  },
];

function statusText(status: PermissionStatus): { label: string; className: string } {
  switch (status) {
    case "granted":
      return { label: "Granted", className: "text-success font-medium" };
    case "denied":
      return { label: "Denied", className: "text-danger font-medium" };
    case "unavailable":
      return { label: "Unavailable", className: "text-mute" };
    case "prompt":
      return { label: "Not granted", className: "text-mute" };
  }
}

function coreStateBadge(state: MacOsPermissionState | "unreachable" | "not_probed"): {
  label: string;
  className: string;
} {
  switch (state) {
    case "granted":
      return { label: "Granted", className: "text-success font-medium" };
    case "denied":
      return { label: "Denied", className: "text-danger font-medium" };
    case "unreachable":
      return { label: "API offline", className: "text-mute" };
    case "not_probed":
      return { label: "Managed by macOS", className: "text-mute" };
    default:
      return { label: "Unknown", className: "text-mute" };
  }
}

export function PermissionsPage() {
  const [notifStatus, setNotifStatus] = useState<PermissionStatus | null>(null);
  const [requesting, setRequesting] = useState(false);
  const [coreReport, setCoreReport] = useState<CorePermissionsReport | null>(null);
  const [coreError, setCoreError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [paneError, setPaneError] = useState<string | null>(null);

  const refreshCorePermissions = useCallback(async () => {
    setChecking(true);
    setCoreError(null);
    try {
      const report = await getCorePermissions();
      setCoreReport(report);
    } catch (err) {
      setCoreError(err instanceof Error ? err.message : "Could not reach SAM Core API");
    } finally {
      setChecking(false);
    }
  }, []);

  useEffect(() => {
    void notificationPermissionState().then(setNotifStatus);
    void refreshCorePermissions();
  }, [refreshCorePermissions]);

  const handleRequest = async () => {
    setRequesting(true);
    try {
      setNotifStatus(await requestNotificationPermission());
    } finally {
      setRequesting(false);
    }
  };

  const handleOpenPane = async (pane: MacosPrivacyPane) => {
    setPaneError(null);
    try {
      await openMacosPrivacyPane(pane);
    } catch (err) {
      setPaneError(err instanceof Error ? err.message : "Could not open System Settings pane");
    }
  };

  const resolveCoreRowState = (key: CorePermissionRow["key"]) => {
    if (coreError || !coreReport) return coreStateBadge("unreachable");
    if (key === "screen_recording") return coreStateBadge(coreReport.screen_recording);
    if (key === "accessibility") return coreStateBadge(coreReport.accessibility);
    return coreStateBadge("not_probed");
  };

  const sig = coreReport?.bundle_signature;

  return (
    <div className="space-y-6">
      <PageHeader
        title="Permissions"
        description="Live permission and bundle-integrity status for SAM on this Mac."
      />

      <section className="space-y-3">
        <h2 className="text-sm font-semibold text-ink">Desktop app</h2>
        <div className="rounded-lg border border-line bg-surface p-4">
          <div className="flex items-center justify-between gap-4">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-medium text-ink">Notifications</span>
                <ModeBadge mode="live" />
              </div>
              <p className="mt-0.5 text-xs text-mute">
                Lets SAM tell you about finished tasks without keeping the window open.
              </p>
            </div>
            <div className="flex items-center gap-3">
              {notifStatus && (
                <span className={`text-sm ${statusText(notifStatus).className}`}>
                  {statusText(notifStatus).label}
                </span>
              )}
              {notifStatus && notifStatus !== "granted" && notifStatus !== "unavailable" && (
                <Button size="sm" variant="secondary" loading={requesting} onClick={() => void handleRequest()}>
                  Request
                </Button>
              )}
            </div>
          </div>
          {!isNative() && (
            <p className="mt-2 text-xs text-mute">
              Running in a plain browser tab right now — open SAM.app to manage native permissions.
            </p>
          )}
        </div>
      </section>

      <section className="space-y-3">
        <div className="flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-ink">SAM Core (macOS)</h2>
            <ModeBadge mode="live" />
          </div>
          <Button
            size="sm"
            variant="secondary"
            loading={checking}
            onClick={() => void refreshCorePermissions()}
          >
            <FiRefreshCw size={12} /> Re-check
          </Button>
        </div>

        {coreReport?.stale_signature_suspected && (
          <div className="flex items-start gap-3 rounded-lg border border-warn/40 bg-warn/10 p-3.5 text-xs text-ink">
            <FiAlertTriangle size={16} className="mt-0.5 shrink-0 text-warn" />
            <div className="space-y-1">
              <p className="font-semibold">
                macOS may still be rejecting a previously granted toggle
              </p>
              <p className="text-mute leading-relaxed">
                {sig && !sig.valid
                  ? `Bundle signature check failed (${sig.detail}).`
                  : "Because SAM uses a local ad-hoc signature, updating or rebuilding SAM.app changes its code hash while the old toggle stays checked in System Settings."}
                {" "}Open <strong>Screen & System Audio Recording</strong>, toggle <strong>SAM</strong> off and back on, then fully quit (<kbd className="rounded border border-line px-1">Cmd+Q</kbd>) and reopen SAM.
              </p>
            </div>
          </div>
        )}

        {paneError && (
          <p className="rounded-md border border-danger/30 bg-danger/10 px-3 py-2 text-xs text-danger">
            {paneError}
          </p>
        )}

        <div className="divide-y divide-line rounded-lg border border-line bg-surface">
          {CORE_PERMISSIONS.map((perm) => {
            const state = resolveCoreRowState(perm.key);
            return (
              <div key={perm.key} className="flex flex-wrap items-center justify-between gap-4 p-4">
                <div className="min-w-[220px] flex-1">
                  <span className="text-sm font-medium text-ink">{perm.name}</span>
                  <p className="mt-0.5 text-xs text-mute">
                    {perm.owner} — {perm.why}
                  </p>
                </div>
                <div className="flex items-center gap-3">
                  <span className={`text-xs ${state.className}`}>{state.label}</span>
                  {isNative() && (
                    <Button
                      size="sm"
                      variant="ghost"
                      onClick={() => void handleOpenPane(perm.pane)}
                    >
                      <FiExternalLink size={12} /> Settings
                    </Button>
                  )}
                </div>
              </div>
            );
          })}
        </div>

        {sig && (
          <p className="text-[11px] text-mute font-mono-data">
            Bundle seal ({sig.app_path}): {sig.valid ? "valid" : "invalid"}
            {sig.adhoc ? " · ad-hoc signed" : ""}
            {!sig.valid && sig.detail ? ` · ${sig.detail}` : ""}
          </p>
        )}
      </section>
    </div>
  );
}
