import { useEffect, useState, type ChangeEvent } from "react";
import { PageHeader } from "@/components/PageHeader";
import { Card } from "@/components/Card";
import { Switch } from "@/components/Switch";
import { SETTINGS_SCHEMA, type SettingField } from "./types";
import { useRuntime, useRuntimePolling } from "@/stores/runtime";
import { Button } from "@/components/Button";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { isNative, launchAtLoginEnabled, setLaunchAtLogin, openOllamaDownload, repairRuntimeConfiguration } from "@/lib/native";
import { getSettings, updateSettings, getVoiceCatalog, type VoicePreset } from "@/api/client";
import { useProfile } from "@/features/profile/ProfileContext";
import { useVoice } from "@/features/voice/VoiceProvider";
import { ThemePicker } from "@/features/theme/ThemePicker";
import { FiShield, FiLogOut, FiLogIn, FiEdit3, FiVolume2, FiCpu, FiPlay } from "react-icons/fi";

type FormState = Record<string, string | number | boolean>;

// Stacks label-over-control below sm rather than a fixed-width input beside
// a label — at narrow widths (this page has long labels: "Founder Mode
// classifier model" etc.) side-by-side was tight against a fixed w-48
// input. Found by re-reading the layout with a phone-width viewport in
// mind, not by running one.
const ROW = "flex flex-col gap-1.5 py-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4";

function initialState(): FormState {
  const state: FormState = {};
  for (const section of SETTINGS_SCHEMA) {
    for (const field of section.fields) state[field.key] = field.default;
  }
  return state;
}

function Field({
  field,
  value,
  onChange,
}: {
  field: SettingField;
  value: string | number | boolean;
  onChange: (v: string | number | boolean) => void;
}) {
  if (field.type === "path") {
    return (
      <div className={ROW}>
        <span className="min-w-0 text-sm text-mute">{field.label}</span>
        <span
          className="min-w-0 max-w-full sm:max-w-[55%] truncate font-mono-data text-xs text-unverified sm:text-right"
          title={String(value)}
        >
          {String(value)}
        </span>
      </div>
    );
  }

  if (field.type === "readonly") {
    return (
      <div className={ROW}>
        <div className="min-w-0 flex-1">
          <p className="text-sm text-mute">{field.label}</p>
          {field.description && <p className="text-xs text-mute">{field.description}</p>}
        </div>
        <span className="min-w-0 max-w-full sm:max-w-[55%] truncate font-mono-data text-xs text-unverified sm:text-right">
          {String(value)}
        </span>
      </div>
    );
  }

  if (field.type === "toggle") {
    return (
      <div className="flex items-center justify-between gap-4 py-2.5">
        <div className="min-w-0 flex-1">
          <p className="text-sm text-ink">{field.label}</p>
          {field.description && <p className="text-xs text-mute">{field.description}</p>}
        </div>
        <div className="shrink-0">
          <Switch checked={Boolean(value)} onChange={onChange} label={field.label} />
        </div>
      </div>
    );
  }

  if (field.type === "select") {
    return (
      <div className={ROW}>
        <span className="min-w-0 flex-1 text-sm text-ink">{field.label}</span>
        <select
          value={String(value)}
          onChange={(e: ChangeEvent<HTMLSelectElement>) => onChange(e.target.value)}
          className="h-8 w-full rounded-md border border-line bg-void px-2.5 text-sm text-ink sm:w-auto sm:min-w-[13rem]"
        >
          {field.options?.map((o) => (
            <option key={o} value={o}>
              {o}
            </option>
          ))}
        </select>
      </div>
    );
  }

  return (
    <div className={ROW}>
      <div className="min-w-0 flex-1">
        <span className="text-sm text-ink">{field.label}</span>
        {field.description && <p className="text-xs text-mute">{field.description}</p>}
      </div>
      <input
        type={field.type === "password" ? "password" : field.type === "number" ? "number" : "text"}
        value={String(value)}
        onChange={(e: ChangeEvent<HTMLInputElement>) =>
          onChange(field.type === "number" ? Number(e.target.value) : e.target.value)
        }
        className="h-8 w-full rounded-md border border-line bg-void px-2.5 text-sm text-ink sm:w-56 sm:text-right"
      />
    </div>
  );
}

export function SettingsPage() {
  const [values, setValues] = useState<FormState>(initialState);
  const [dirty, setDirty] = useState<Set<string>>(new Set());
  const [settingsLoading, setSettingsLoading] = useState(true);
  const [settingsSaving, setSettingsSaving] = useState(false);
  const [settingsMessage, setSettingsMessage] = useState<string | null>(null);
  const [launchAtLogin, setLaunchAtLoginValue] = useState<boolean | null>(null);
  const [launchAtLoginError, setLaunchAtLoginError] = useState<string | null>(null);
  const [pullName, setPullName] = useState("");
  const [confirmPull, setConfirmPull] = useState(false);
  const [ollamaActionMessage, setOllamaActionMessage] = useState<string | null>(null);
  const [runtimeRepairing, setRuntimeRepairing] = useState(false);
  const runtime = useRuntime();
  useRuntimePolling();

  const { profile, isSignedIn, openProfileModal, openSignInModal, signOut } = useProfile();
  const { audioConfig, setAudioConfig, speak, wakeWordEnabled, setWakeWordEnabled } = useVoice();
  const [testingVoice, setTestingVoice] = useState(false);
  const [voicePresets, setVoicePresets] = useState<VoicePreset[]>([]);

  useEffect(() => {
    let active = true;
    getVoiceCatalog()
      .then((res) => {
        if (active && Array.isArray(res.voices)) setVoicePresets(res.voices);
      })
      .catch(() => {});
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let current = true;
    void getSettings().then((stored) => {
      if (!current) return;
      setValues((previous) => ({ ...previous, ...Object.fromEntries(
        Object.entries(stored).map(([key, value]) => [key, value ?? ""])
      ) }));
      setSettingsMessage(null);
    }).catch(() => {
      if (current) setSettingsMessage("Saved settings could not be loaded. Check that SAM is running.");
    }).finally(() => { if (current) setSettingsLoading(false); });
    return () => { current = false; };
  }, []);

  useEffect(() => {
    if (!isNative()) return;
    void runtime.refreshModels();
  }, [runtime.refreshModels]);

  useEffect(() => {
    if (!isNative()) return;
    void launchAtLoginEnabled().then(setLaunchAtLoginValue).catch((error) => {
      setLaunchAtLoginError(error instanceof Error ? error.message : "Could not read startup preference.");
    });
  }, []);

  const setField = (key: string, value: string | number | boolean) => {
    setValues((prev) => ({ ...prev, [key]: value }));
    setDirty((prev) => new Set(prev).add(key));
    setSettingsMessage(null);
  };

  const saveSettings = async () => {
    if (dirty.size === 0) return;
    setSettingsSaving(true);
    try {
      const changed = Object.fromEntries([...dirty].map((key) => [key, values[key]]));
      await updateSettings(changed);
      setDirty(new Set());
      setSettingsMessage("Settings saved. Incognito applies to this session only.");
    } catch (error) {
      setSettingsMessage(error instanceof Error ? `Could not save settings: ${error.message}` : "Could not save settings.");
    } finally {
      setSettingsSaving(false);
    }
  };

  const startOllama = async () => {
    setOllamaActionMessage(null);
    try {
      const result = await runtime.startOllama();
      setOllamaActionMessage(result.message);
    } catch (error) {
      setOllamaActionMessage(error instanceof Error ? error.message : "Could not start Ollama.");
    }
  };

  const getOllama = async () => {
    setOllamaActionMessage(null);
    try {
      setOllamaActionMessage(await openOllamaDownload());
    } catch (error) {
      setOllamaActionMessage(error instanceof Error ? error.message : "Could not open Ollama's installation route.");
    }
  };

  const repairRuntime = async () => {
    setRuntimeRepairing(true);
    setSettingsMessage(null);
    try {
      await repairRuntimeConfiguration();
      await runtime.startProcess("api");
      await runtime.refresh();
      setSettingsMessage("SAM runtime configuration was recreated and the API start was requested.");
    } catch (error) {
      setSettingsMessage(error instanceof Error ? error.message : "Runtime repair failed. Reinstall SAM from its DMG.");
    } finally {
      setRuntimeRepairing(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-5 pb-12">
      <PageHeader
        title="Settings"
        mode="live"
        description="Settings are saved to this device and shared with SAM's runtime. Password fields are never shown after saving."
      />

      {/* Operator Profile Section */}
      <Card as="section" className="space-y-3.5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-3 min-w-0 flex-1">
            <div className="relative flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-void border border-ember/30 text-ink text-sm font-bold shadow-sm">
              <span>{profile.avatar}</span>
              <span
                className={`absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full border-2 border-surface ${
                  isSignedIn ? "bg-success" : "bg-mute"
                }`}
              />
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <h2 className="text-sm font-semibold text-ink truncate">{profile.name}</h2>
                <span className="shrink-0 rounded-md border border-line bg-void px-1.5 py-0.5 font-mono text-[10px] text-mute">
                  {profile.role}
                </span>
                {isSignedIn && (
                  <span className="shrink-0 flex items-center gap-1 font-mono text-[10px] text-success">
                    <FiShield size={11} /> Verified
                  </span>
                )}
              </div>
              <p className="text-xs text-mute mt-0.5 font-mono truncate">
                {profile.handle} · {profile.nodeId}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => openProfileModal("ecosystem")}
              className="flex items-center gap-1"
            >
              <FiCpu size={12} className="text-ember" />
              Ecosystem & TraceOp ({profile.connectedPlatforms?.filter((p) => p.connected).length || 0})
            </Button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => openProfileModal("edit")}
              className="flex items-center gap-1"
            >
              <FiEdit3 size={12} />
              Edit Profile
            </Button>
            {isSignedIn ? (
              <Button
                variant="ghost"
                size="sm"
                onClick={signOut}
                className="text-danger hover:bg-danger/10 hover:text-danger flex items-center gap-1"
              >
                <FiLogOut size={12} />
                Sign Out
              </Button>
            ) : (
              <Button
                variant="primary"
                size="sm"
                onClick={openSignInModal}
                className="flex items-center gap-1"
              >
                <FiLogIn size={12} />
                Sign In
              </Button>
            )}
          </div>
        </div>

        {profile.bio && (
          <p className="text-xs text-mute/90 italic border-t border-line/40 pt-2.5 leading-relaxed">
            "{profile.bio}"
          </p>
        )}
      </Card>

      {/* Voice Priority & Silent Mode Override Section */}
      <Card as="section" className="space-y-3.5">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-sm font-medium text-ink flex items-center gap-1.5">
                <FiVolume2 size={16} className="text-ember shrink-0" />
                <span>Voice Priority Audio & Silent Mode Override</span>
              </h2>
              {audioConfig.overrideSilentMode && (
                <span className="shrink-0 rounded bg-ember/15 border border-ember/30 px-2 py-0.5 text-[10px] font-semibold text-ember-text uppercase tracking-wide">
                  Active
                </span>
              )}
            </div>
            <p className="text-xs text-mute mt-0.5 leading-relaxed">
              Allows SAM's voice to remain audible even when the system master or media volumes are kept low or silent.
            </p>
          </div>
          <Button
            variant="ghost"
            size="sm"
            onClick={async () => {
              setTestingVoice(true);
              try {
                await speak("SAM voice override is active and audible.");
              } finally {
                setTestingVoice(false);
              }
            }}
            disabled={testingVoice}
            className="shrink-0 self-start flex items-center gap-1 text-xs"
          >
            <FiPlay size={12} className="text-ember" />
            {testingVoice ? "Testing..." : "Test Voice"}
          </Button>
        </div>

        <div className="rounded-xl border border-line/60 bg-void/50 p-3.5 space-y-3">
          <div className="flex items-center justify-between gap-4">
            <div className="min-w-0 flex-1">
              <p className="text-sm text-ink">Audible in Silent / Low Volume Mode</p>
              <p className="text-xs text-mute">
                Boosts digital gain amplification node so speech cuts through low speaker levels.
              </p>
            </div>
            <div className="shrink-0">
              <Switch
                checked={audioConfig.overrideSilentMode}
                onChange={(on) => setAudioConfig({ overrideSilentMode: on })}
                label="Audible in Silent Mode"
              />
            </div>
          </div>

          {audioConfig.overrideSilentMode && (
            <div className="border-t border-line/40 pt-3 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <span className="text-mute font-medium">Digital Gain Amplification Boost</span>
                <span className="font-mono text-ink font-semibold">
                  {audioConfig.volumeBoost.toFixed(1)}x (+{Math.round(20 * Math.log10(audioConfig.volumeBoost))} dB)
                </span>
              </div>
              <input
                type="range"
                min="1.0"
                max="2.5"
                step="0.1"
                value={audioConfig.volumeBoost}
                onChange={(e) => setAudioConfig({ volumeBoost: parseFloat(e.target.value) })}
                className="w-full h-1.5 bg-line/80 rounded-lg appearance-none cursor-pointer accent-ember"
              />
              <div className="flex justify-between text-[10px] text-mute">
                <span>1.0x (Standard)</span>
                <span>1.6x (Recommended default)</span>
                <span>2.5x (Maximum amplification)</span>
              </div>
            </div>
          )}

          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between sm:gap-4 border-t border-line/40 pt-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm text-ink">SAM Voice Character</p>
              <p className="text-xs text-mute">
                Pick a neural Kokoro voice personality and click Test Voice above to audition it live.
              </p>
            </div>
            <select
              aria-label="SAM voice preset"
              value={String(values.kokoro_voice || "af_bella")}
              onChange={async (e) => {
                const voice = e.target.value;
                setField("kokoro_voice", voice);
                try {
                  await updateSettings({ kokoro_voice: voice });
                  setDirty((prev) => {
                    const next = new Set(prev);
                    next.delete("kokoro_voice");
                    return next;
                  });
                } catch {
                  // user can still click Save settings
                }
              }}
              className="h-8 w-full sm:w-56 shrink-0 rounded-md border border-line bg-surface px-2.5 text-xs text-ink focus:border-ember focus:outline-none"
            >
              {(voicePresets.length > 0
                ? voicePresets
                : [
                    { id: "af_bella", name: "Bella", accent: "US", gender: "Female", description: "Warm default" },
                    { id: "af_heart", name: "Heart", accent: "US", gender: "Female", description: "Expressive" },
                    { id: "af_sarah", name: "Sarah", accent: "US", gender: "Female", description: "Calm" },
                    { id: "am_adam", name: "Adam", accent: "US", gender: "Male", description: "Deep" },
                    { id: "am_michael", name: "Michael", accent: "US", gender: "Male", description: "Studio" },
                    { id: "bf_emma", name: "Emma", accent: "UK", gender: "Female", description: "British" },
                    { id: "bm_george", name: "George", accent: "UK", gender: "Male", description: "British" },
                  ]
              ).map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name} ({v.accent} · {v.gender})
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center justify-between gap-4 border-t border-line/40 pt-3">
            <div className="min-w-0 flex-1">
              <p className="text-sm text-ink">Wake Word Activation ("Hey SAM")</p>
              <p className="text-xs text-mute">
                Passive listening for "Hey SAM" with floating animated HUD and real-time simultaneous transcription.
              </p>
            </div>
            <div className="shrink-0">
              <Switch
                checked={wakeWordEnabled}
                onChange={(on) => setWakeWordEnabled(on)}
                label="Wake Word Activation"
              />
            </div>
          </div>
        </div>
      </Card>

      {/* Appearance & Color Presets Section */}
      <Card as="section">
        <ThemePicker />
      </Card>

      <Card as="section" className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 flex-1">
          <p className="text-sm text-ink">{settingsLoading ? "Loading saved settings…" : dirty.size ? `${dirty.size} unsaved change${dirty.size === 1 ? "" : "s"}` : "Settings are up to date"}</p>
          {settingsMessage && <p role="status" className="mt-1 text-xs text-mute">{settingsMessage}</p>}
          <p className="mt-1 text-xs text-mute">Leave a password field blank to keep its saved value. API host and port are read-only here; incognito is session-only.</p>
        </div>
        <Button variant="primary" size="sm" className="shrink-0 self-start sm:self-center" disabled={settingsLoading || settingsSaving || dirty.size === 0} onClick={() => void saveSettings()} loading={settingsSaving}>Save settings</Button>
      </Card>

      {isNative() && <Card as="section" className="space-y-3">
        <div>
          <h2 className="text-sm font-medium text-ink">Live runtime and models</h2>
          <p className="text-xs text-mute">These controls use the same runtime state as onboarding.</p>
        </div>
        {runtime.error && <>
          <p className="text-xs text-danger">Runtime status: {runtime.error}</p>
          <Button variant="secondary" size="sm" disabled={runtimeRepairing} loading={runtimeRepairing} onClick={() => void repairRuntime()}>Repair runtime setup</Button>
        </>}
        <p className="text-xs text-mute">API: {runtime.snapshot?.processes.api?.state ?? (runtime.loading ? "checking" : "unknown")} · Ollama: {runtime.snapshot?.ollama.state ?? "unknown"}</p>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" size="sm" onClick={() => void runtime.startProcess("api")}>Start SAM API</Button>
          {runtime.snapshot?.ollama.state === "NOT_INSTALLED" ?
            <Button variant="secondary" size="sm" onClick={() => void getOllama()}>Get Ollama</Button> :
            <Button variant="secondary" size="sm" onClick={() => void startOllama()}>Start Ollama</Button>}
          <Button variant="ghost" size="sm" onClick={() => { void runtime.refresh(); void runtime.refreshModels(); }}>Refresh status</Button>
        </div>
        {runtime.snapshot?.ollama.state === "NOT_INSTALLED" && <p className="text-xs text-mute">SAM does not bundle Ollama. Use Get Ollama for the supported installation route, then return and refresh. You can also configure a reachable Ollama endpoint in Brain settings.</p>}
        {runtime.snapshot?.ollama.state === "STOPPED" && <p className="text-xs text-mute">Ollama is installed but not responding. Start it here, open the Ollama app, or check the configured Ollama host.</p>}
        {ollamaActionMessage && <p role="status" className="text-xs text-mute">{ollamaActionMessage}</p>}
        <div className="flex items-center justify-between gap-4 border-t border-line/60 pt-3">
          <div className="min-w-0 flex-1">
            <p className="text-sm text-ink">Open SAM at login</p>
            <p className="text-xs text-mute">SAM will start its backend when the desktop app opens.</p>
            {launchAtLoginError && <p className="text-xs text-danger">{launchAtLoginError}</p>}
          </div>
          <div className="shrink-0">
            <Switch
              checked={launchAtLogin ?? false}
              disabled={launchAtLogin === null}
              onChange={(enabled) => {
                setLaunchAtLoginError(null);
                void setLaunchAtLogin(enabled).then(setLaunchAtLoginValue).catch((error) => {
                  setLaunchAtLoginError(error instanceof Error ? error.message : "Could not update startup preference.");
                });
              }}
              label="Open SAM at login"
            />
          </div>
        </div>
        {runtime.models && <>
          <p className="text-xs text-mute">Selected: {runtime.models.selected_model} · Active: {runtime.models.active_model ?? "none"}</p>
          {runtime.models.models.length === 0 && <p className="text-xs text-warn">No model is installed. SAM's model-backed chat, planning, and other Brain features remain unavailable until you choose and download one.</p>}
          <div className="flex flex-wrap items-center gap-2">
            <select aria-label="Select installed model" value={runtime.models.selected_model} onChange={(e) => void runtime.selectModel(e.target.value)} className="h-8 rounded-md border border-line bg-void px-2.5 text-sm text-ink">
              {runtime.models.models.filter((model) => model.compatibility !== "incompatible").map((model) => <option key={model.name} value={model.name}>{model.name}</option>)}
            </select>
            <Button variant="ghost" size="sm" onClick={() => void runtime.refreshModels()}>Refresh models</Button>
          </div>
        </>}
        <div className="flex flex-wrap items-center gap-2">
          <input aria-label="Model to download" value={pullName} onChange={(e) => setPullName(e.target.value)} placeholder="Model name (downloads can be large)" className="h-8 min-w-0 flex-1 rounded-md border border-line bg-void px-2.5 text-sm text-ink" />
          <Button variant="secondary" size="sm" disabled={!pullName || runtime.pulling || runtime.snapshot?.ollama.state !== "READY"} onClick={() => setConfirmPull(true)}>{runtime.pullError ? "Retry model download" : "Download model"}</Button>
          {runtime.pulling && <Button variant="ghost" size="sm" onClick={() => void runtime.cancelPull()}>Cancel download</Button>}
        </div>
        {runtime.pullProgress && <p className="text-xs text-mute">{runtime.pullProgress.name}: {runtime.pullProgress.status}{runtime.pullProgress.total ? ` (${Math.round(100 * (runtime.pullProgress.completed ?? 0) / runtime.pullProgress.total)}%)` : ""}</p>}
        {(runtime.pullError || runtime.modelsError) && <p className="text-xs text-danger">{runtime.pullError || runtime.modelsError}</p>}
      </Card>}

      <ConfirmDialog
        open={confirmPull}
        title="Download this model?"
        description={`Ollama will download ${pullName || "the selected model"}. Model downloads can require several gigabytes of storage and network data. Check available disk space before confirming. The download can be cancelled and retried later.`}
        confirmLabel="Download model"
        destructive={false}
        onConfirm={() => { setConfirmPull(false); if (pullName.trim()) void runtime.pullModel(pullName.trim()); }}
        onCancel={() => setConfirmPull(false)}
      />

      <nav aria-label="Settings sections" className="flex flex-wrap gap-1.5 border-b border-line/60 pb-3 text-xs text-mute">
        {SETTINGS_SCHEMA.map((s) => (
          <a
            key={s.id}
            href={`#${s.id}`}
            className="rounded-full border border-line/60 bg-surface/80 px-2.5 py-1 hover:border-ember/40 hover:text-ember-text transition-colors"
          >
            {s.title}
          </a>
        ))}
      </nav>

      {SETTINGS_SCHEMA.map((section) => (
        <Card as="section" key={section.id} id={section.id} className="scroll-mt-4 space-y-2">
          <h2 className="text-sm font-semibold text-ink">{section.title}</h2>
          {section.note && (
            <p
              className={`rounded-md border px-3 py-2 text-xs leading-relaxed ${
                section.note.tone === "danger"
                  ? "border-danger/25 bg-danger/5 text-danger"
                  : "border-warn/25 bg-warn/5 text-warn"
              }`}
            >
              {section.note.text}
            </p>
          )}
          <div className="divide-y divide-line/60">
            {section.fields.map((field) => (
              <Field key={field.key} field={field} value={values[field.key]} onChange={(v) => setField(field.key, v)} />
            ))}
          </div>
        </Card>
      ))}
    </div>
  );
}
