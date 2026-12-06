import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { ReactNode } from "react";
import { TERMINAL_PHASES } from "@/api/types";
import { transcribeVoiceStream } from "@/api/client";
import { blobToBase64 } from "@/lib/file";
import { isNative, runtimeApiBaseUrl } from "@/lib/native";
import { speechService } from "@/services/speech";
import { useTaskSession } from "@/stores/taskSession";
import { createAudioPlayer, getVoiceAudioConfig, setVoiceAudioConfig } from "./player";
import type { AudioContextLike, VoiceAudioConfig } from "./player";
import { describeMicError, startRecording } from "./recorder";
import type { RecorderCtor, RecorderDeps, StreamLike } from "./recorder";
import { speakReply } from "./speak";
import { createVoiceController } from "./voiceController";
import { isBusy, isCapturing } from "./voiceMachine";
import type { VoiceState } from "./voiceMachine";
import {
  FALLBACK_VOICE_NOTICE,
  micLabel,
  micUnavailableReason,
  NO_VOICE_NOTICE,
  shortStatus,
  statusText,
} from "./voiceText";
import type { VoiceEnvironment } from "./voiceText";
import { createWebviewVoice } from "./webviewVoice";
import type { UtteranceLike } from "./webviewVoice";
import { replyToSpeak } from "./speechText";
import { formatTranscript, mergeSeedAndLiveTranscript } from "./liveTranscription";
import {
  concatInt16Chunks,
  createPcmStreamMonitor,
  int16ToBase64,
  playWakeChime,
  TARGET_SAMPLE_RATE,
} from "./liveAudioStream";

/**
 * Touch-to-talk for the desktop app: the React side. The behaviour lives in
 * voiceController.ts (tested in Node without a browser); this file connects
 * it to the browser's microphone and speakers, to the task session (which
 * creates and tracks the voice task), and to React.
 *
 * Voice is not a second assistant: a recording is sent through the same
 * gateway, Brain and Hands as a typed message (an "audio" attachment on a
 * task), and the task's reply is spoken by the engine SAM already has.
 */

const SPEAK_REPLIES_KEY = "sam.desktop.voice.speak-replies.v1";
const WAKE_WORD_ENABLED_KEY = "sam.desktop.voice.wake-word-enabled.v1";
/** After this long on one step, say what the likely reason is. */
const SLOW_AFTER_MS = 8000;

function readWakeWordEnabled(): boolean {
  try {
    return window.localStorage.getItem(WAKE_WORD_ENABLED_KEY) !== "off";
  } catch {
    return true;
  }
}

function writeWakeWordEnabled(on: boolean): void {
  try {
    window.localStorage.setItem(WAKE_WORD_ENABLED_KEY, on ? "on" : "off");
  } catch {
    // ignore
  }
}

// ─── the browser, behind the shapes the voice modules expect ─────────────

function browserRecorderDeps(): RecorderDeps {
  const devices = typeof navigator !== "undefined" ? navigator.mediaDevices : undefined;
  return {
    getUserMedia: devices && typeof devices.getUserMedia === "function" ? (constraints) => devices.getUserMedia(constraints) : undefined,
    MediaRecorder: typeof MediaRecorder !== "undefined" ? (MediaRecorder as unknown as RecorderCtor) : undefined,
  };
}

function browserVoiceEnvironment(): VoiceEnvironment {
  const deps = browserRecorderDeps();
  return { hasMicrophoneApi: deps.getUserMedia !== undefined, hasRecorderApi: deps.MediaRecorder !== undefined };
}

function makeAudioContext(): AudioContextLike | null {
  const scope = window as unknown as { AudioContext?: new () => unknown; webkitAudioContext?: new () => unknown };
  const Context = scope.AudioContext ?? scope.webkitAudioContext;
  return Context ? (new Context() as AudioContextLike) : null;
}

function makeWebviewVoice() {
  if (typeof window === "undefined" || !("speechSynthesis" in window) || typeof SpeechSynthesisUtterance === "undefined") {
    return undefined;
  }
  const synth = window.speechSynthesis;
  return createWebviewVoice(
    {
      speak: (utterance) => synth.speak(utterance as unknown as SpeechSynthesisUtterance),
      cancel: () => synth.cancel(),
    },
    (text) => {
      const utterance = new SpeechSynthesisUtterance(text);
      const voices = synth.getVoices();
      if (voices.length > 0) {
        const localVoice = voices.find((voice) => voice.localService) || voices.find((voice) => voice.lang.startsWith("en")) || voices[0];
        if (localVoice) utterance.voice = localVoice;
      }
      return utterance as unknown as UtteranceLike;
    },
  );
}

function readSpeakReplies(): boolean {
  try {
    return window.localStorage.getItem(SPEAK_REPLIES_KEY) !== "off";
  } catch {
    return true; // storage can be unavailable; spoken replies are the default
  }
}

function writeSpeakReplies(on: boolean): void {
  try {
    window.localStorage.setItem(SPEAK_REPLIES_KEY, on ? "on" : "off");
  } catch {
    // The choice still holds for this session.
  }
}

// ─── context ─────────────────────────────────────────────────────────────

export interface VoiceValue {
  state: VoiceState;
  /** Why the mic can't be used at all right now; null when it can. */
  unavailableReason: string | null;
  /** One line on what is happening and what the user can do; "" when idle. */
  status: string;
  /** One or two words for a compact indicator; "" when idle. */
  shortStatus: string;
  /** What pressing the mic button does right now. */
  micLabel: string;
  /** The mic button: talk, send, or (while SAM is busy) stop. */
  press: () => void;
  /** Stop listening, working or speaking. */
  stop: () => void;
  dismissError: () => void;
  speakReplies: boolean;
  setSpeakReplies: (on: boolean) => void;
  /** Digital audio boost & silent mode override configuration */
  audioConfig: VoiceAudioConfig;
  setAudioConfig: (cfg: Partial<VoiceAudioConfig>) => void;
  /** Explicitly speak a text snippet out loud using SAM's voice */
  speak: (text: string) => Promise<void>;
  /** Live simultaneous transcript being spoken in real-time */
  liveTranscript: string;
  setLiveTranscript: (text: string) => void;
  /** Whether the user is manually editing the live transcript (pauses overwrite & auto-send) */
  setTranscriptEditing: (editing: boolean) => void;
  /** Normalized microphone RMS energy in [0, 1] for live waveform animation */
  micLevel: number;
  /** True while local Whisper is actively transcribing the live stream */
  transcribingLive: boolean;
  /** Whether wake word detection is active */
  wakeWordEnabled: boolean;
  setWakeWordEnabled: (on: boolean) => void;
  /** Passive wake listener health: active, off, or blocked */
  wakeListeningStatus: "active" | "off" | "blocked";
  wakeError: string | null;
  /** Transient flag when wake word is detected to trigger visual animations */
  wakeWordDetected: boolean;
  clearWakeWordDetected: () => void;
  /** Remaining ms before hands-free wake-word command auto-submits, or null */
  autoSendCountdownMs: number | null;
  cancelAutoSend: () => void;
  /** Submits the user-rectified text as an execution task to SAM */
  submitRectifiedText: (text: string) => Promise<void>;
  /** A quiet, one-off message that is not an error; null when there is none. */
  notice: string | null;
  dismissNotice: () => void;
}

const VoiceContext = createContext<VoiceValue | null>(null);

export function VoiceProvider({
  children,
  enableWakeWordListener = true,
}: {
  children: ReactNode;
  enableWakeWordListener?: boolean;
}) {
  const { sessionTasks, events, health, submitTask, cancelTask } = useTaskSession();
  const [speakReplies, setSpeakRepliesState] = useState<boolean>(readSpeakReplies);
  const [audioConfig, setAudioConfigState] = useState<VoiceAudioConfig>(getVoiceAudioConfig);
  const [liveTranscript, setLiveTranscriptState] = useState<string>("");
  const [wakeWordEnabled, setWakeWordEnabledState] = useState<boolean>(readWakeWordEnabled);
  const [wakeWordDetected, setWakeWordDetected] = useState<boolean>(false);
  const [wakeListeningStatus, setWakeListeningStatus] = useState<"active" | "off" | "blocked">("off");
  const [wakeError, setWakeError] = useState<string | null>(null);
  const [micLevel, setMicLevel] = useState<number>(0);
  const [transcribingLive, setTranscribingLive] = useState<boolean>(false);
  const [autoSendCountdownMs, setAutoSendCountdownMs] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const shownNotices = useRef(new Set<string>());

  const activeStreamRef = useRef<StreamLike | null>(null);
  const wakeCommandSeedRef = useRef<string>("");
  const wakeActivatedRef = useRef<boolean>(false);
  const userEditingRef = useRef<boolean>(false);
  const autoSendCancelledRef = useRef<boolean>(false);
  const latestTranscriptRef = useRef<string>("");
  const wakeBannerTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const setLiveTranscript = useCallback((text: string) => {
    latestTranscriptRef.current = text;
    setLiveTranscriptState(text);
  }, []);

  const cancelAutoSend = useCallback(() => {
    autoSendCancelledRef.current = true;
    setAutoSendCountdownMs(null);
  }, []);

  const setTranscriptEditing = useCallback(
    (editing: boolean) => {
      userEditingRef.current = editing;
      if (editing) {
        cancelAutoSend();
      }
    },
    [cancelAutoSend],
  );

  const triggerWakeBanner = useCallback(() => {
    if (wakeBannerTimerRef.current !== null) {
      clearTimeout(wakeBannerTimerRef.current);
    }
    setWakeWordDetected(true);
    wakeBannerTimerRef.current = setTimeout(() => {
      setWakeWordDetected(false);
      wakeBannerTimerRef.current = null;
    }, 3500);
  }, []);

  const setWakeWordEnabled = useCallback((on: boolean) => {
    setWakeWordEnabledState(on);
    writeWakeWordEnabled(on);
    if (!on) {
      setWakeListeningStatus("off");
      setWakeError(null);
    }
  }, []);

  const clearWakeWordDetected = useCallback(() => {
    if (wakeBannerTimerRef.current !== null) {
      clearTimeout(wakeBannerTimerRef.current);
      wakeBannerTimerRef.current = null;
    }
    setWakeWordDetected(false);
  }, []);

  const showNotice = useCallback((text: string) => {
    if (shownNotices.current.has(text)) return; // once per session is enough
    shownNotices.current.add(text);
    setNotice(text);
  }, []);

  // The controller outlives renders; it reaches the session's functions
  // through this ref so it never calls a stale one.
  const latest = useRef({ submitTask, cancelTask, showNotice });
  latest.current = { submitTask, cancelTask, showNotice };

  const player = useMemo(() => createAudioPlayer(makeAudioContext), []);
  const webviewSpeak = useMemo(makeWebviewVoice, []);

  const controller = useMemo(
    () =>
      createVoiceController({
        startRecording: (signal) =>
          startRecording(browserRecorderDeps(), {
            signal,
            onStreamReady: (stream) => {
              activeStreamRef.current = stream;
            },
          }),
        encode: blobToBase64,
        submit: async (request) => {
          const task = await latest.current.submitTask(request);
          return task ? task.task_id : null;
        },
        cancelTask: (taskId) => latest.current.cancelTask(taskId),
        speak: (text, signal, onAudioStart) =>
          speakReply(
            text,
            {
              synthesize: (reply, abortSignal) => speechService.synthesize(reply, abortSignal),
              play: (audio) => player.play(audio),
              webviewSpeak,
              onAudioStart,
              notices: { fallback: FALLBACK_VOICE_NOTICE, unavailable: NO_VOICE_NOTICE },
            },
            signal,
          ),
        unlockAudio: () => player.unlock(),
        stopAudio: () => player.stop(),
        onNotice: (text) => latest.current.showNotice(text),
      }),
    [player, webviewSpeak],
  );

  const state = useSyncExternalStore(controller.subscribe, controller.getState, controller.getState);

  // Leaving (the window closes, or the app unmounts) must not leave the
  // microphone open.
  useEffect(() => () => controller.dispose(), [controller]);

  // When the voice task reaches a final state, say its reply.
  useEffect(() => {
    if (state.kind !== "working") return;
    const task = sessionTasks.find((candidate) => candidate.task_id === state.taskId);
    if (task && TERMINAL_PHASES.has(task.status as never)) {
      spokenTaskIds.current.add(task.task_id);
      activeTaskIdsInSession.current.delete(task.task_id);
      controller.taskFinished(task, speakReplies);
    }
  }, [state, sessionTasks, speakReplies, controller]);

  // Esc stops whatever voice is doing.
  const busy = isBusy(state);
  useEffect(() => {
    if (!busy) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      const target = event.target;
      if (target instanceof Element && target.closest(
        "[data-quick-assistant], input, textarea, select, [contenteditable='true'], [role='dialog'], [role='listbox']",
      )) return;
      if (!event.defaultPrevented) controller.stop();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [busy, controller]);

  // The microphone must not stay open behind a hidden window.
  const capturing = isCapturing(state);
  useEffect(() => {
    if (!capturing) return;
    const onHidden = () => {
      if (document.visibilityState === "hidden") controller.stop();
    };
    document.addEventListener("visibilitychange", onHidden);
    window.addEventListener("pagehide", onHidden);
    return () => {
      document.removeEventListener("visibilitychange", onHidden);
      window.removeEventListener("pagehide", onHidden);
    };
  }, [capturing, controller]);

  // What the voice task is doing now.
  const voiceTaskId = state.kind === "working" || state.kind === "speaking" ? state.taskId : null;
  const voiceTask = voiceTaskId ? sessionTasks.find((task) => task.task_id === voiceTaskId) : undefined;
  const lastEvent = events.length > 0 ? events[events.length - 1] : undefined;
  const taskMessage = lastEvent && lastEvent.task_id === voiceTaskId ? lastEvent.message : null;
  const phase = voiceTask?.status ?? null;

  // A step that takes a while is probably a first-use download: say so.
  const slowStep = (state.kind === "working" && phase === "perceiving") || (state.kind === "speaking" && state.preparing);
  useEffect(() => {
    setSlow(false);
    if (!slowStep) return;
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, [slowStep, voiceTaskId]);

  const environment = useMemo(browserVoiceEnvironment, []);
  const unavailableReason = micUnavailableReason(environment, health ? health.whisper_available : null);

  const setSpeakReplies = useCallback((on: boolean) => {
    setSpeakRepliesState(on);
    writeSpeakReplies(on);
  }, []);

  const setAudioConfig = useCallback(
    (cfg: Partial<VoiceAudioConfig>) => {
      setVoiceAudioConfig(cfg);
      const updated = getVoiceAudioConfig();
      setAudioConfigState(updated);
      player.configureAudio(updated);
    },
    [player],
  );

  const speakText = useCallback(
    async (text: string) => {
      if (!text || !text.trim()) return;
      player.stop(); // Stop any currently playing audio immediately to prevent overlap
      if (typeof window !== "undefined" && window.speechSynthesis) {
        try {
          window.speechSynthesis.cancel();
        } catch {
          // ignore
        }
      }
      try {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 1200); // 1.2s timeout for fast fallback
        try {
          const audio = await speechService.synthesize(text, controller.signal);
          clearTimeout(timeout);
          await player.play(audio);
          return;
        } catch {
          clearTimeout(timeout);
        }

        // Fast fallback to browser webview speech when server synthesis times out or is busy
        if (webviewSpeak) {
          try {
            await webviewSpeak(text, new AbortController().signal);
          } catch {
            // ignore
          }
        }
      } catch {
        // ignore
      }
    },
    [player, webviewSpeak]
  );

  // Spoken replies for completed tasks in the session when speakReplies is on.
  // CRITICAL: We seed existing historical/restored tasks so SAM NEVER speaks past tasks on app startup!
  const initialRestoredSeen = useRef(false);
  const spokenTaskIds = useRef(new Set<string>());
  const activeTaskIdsInSession = useRef(new Set<string>());

  useEffect(() => {
    // 1. Initial mount / session restore: mark all existing tasks as already seen
    if (!initialRestoredSeen.current) {
      for (const task of sessionTasks) {
        spokenTaskIds.current.add(task.task_id);
        if (!TERMINAL_PHASES.has(task.status as never)) {
          activeTaskIdsInSession.current.add(task.task_id);
        }
      }
      initialRestoredSeen.current = true;
      return;
    }

    // 2. Track newly submitted active tasks in this live session
    for (const task of sessionTasks) {
      if (!TERMINAL_PHASES.has(task.status as never)) {
        activeTaskIdsInSession.current.add(task.task_id);
      }
    }

    // 3. Only speak replies for tasks that were actively run IN THIS SESSION and just completed
    if (!speakReplies) return;
    const currentVoiceTaskId = "taskId" in state ? state.taskId : undefined;
    for (const task of sessionTasks) {
      if (
        TERMINAL_PHASES.has(task.status as never) &&
        activeTaskIdsInSession.current.has(task.task_id) &&
        !spokenTaskIds.current.has(task.task_id)
      ) {
        spokenTaskIds.current.add(task.task_id);
        activeTaskIdsInSession.current.delete(task.task_id);
        // Avoid duplicate speech if the voice controller already owns and speaks this task
        if (currentVoiceTaskId === task.task_id) continue;

        const reply = replyToSpeak(task);
        if (reply) {
          void speakText(reply);
        }
      }
    }
  }, [sessionTasks, speakReplies, speakText, state]);

  const submitRectifiedText = useCallback(
    async (rectified: string) => {
      const text = rectified.trim();
      if (!text) return;
      wakeActivatedRef.current = false;
      wakeCommandSeedRef.current = "";
      userEditingRef.current = false;
      autoSendCancelledRef.current = false;
      setAutoSendCountdownMs(null);
      clearWakeWordDetected();
      controller.stop();
      setLiveTranscript("");
      await latest.current.submitTask({
        instruction: text,
        input_type: "text",
        attachments: [],
      });
    },
    [controller, setLiveTranscript, clearWakeWordDetected],
  );

  const pressMic = useCallback(() => {
    if (state.kind === "idle" || state.kind === "error") {
      wakeActivatedRef.current = false;
      wakeCommandSeedRef.current = "";
      userEditingRef.current = false;
      autoSendCancelledRef.current = false;
      setAutoSendCountdownMs(null);
      setLiveTranscript("");
    }
    controller.press();
  }, [state.kind, controller, setLiveTranscript]);

  // Reset session-scoped transient live voice state when leaving capture
  useEffect(() => {
    if (state.kind !== "listening" && state.kind !== "starting") {
      activeStreamRef.current = null;
      setMicLevel(0);
      setTranscribingLive(false);
      setAutoSendCountdownMs(null);
      if (state.kind !== "sending") {
        wakeActivatedRef.current = false;
        wakeCommandSeedRef.current = "";
      }
    }
  }, [state.kind]);

  // Live simultaneous real-time transcription while listening (Web Audio PCM16 + local Whisper)
  useEffect(() => {
    if (state.kind !== "listening") return;
    if (typeof window === "undefined") return;

    const stream = activeStreamRef.current as MediaStream | null;
    if (!stream) return;

    let cancelled = false;
    let inFlight = false;
    let totalSamples = 0;
    let lastTranscribedSamples = 0;
    let lastSpeechAt = Date.now();
    let hasSpoken = Boolean(wakeCommandSeedRef.current);
    let lastLevelUiAt = 0;
    const chunks: Int16Array[] = [];
    const MAX_LIVE_SAMPLES = TARGET_SAMPLE_RATE * 25; // up to 25s rolling utterance
    const SILENCE_PRE_COUNTDOWN_MS = 1100;
    const AUTO_SEND_DURATION_MS = 2200;

    userEditingRef.current = false;
    autoSendCancelledRef.current = false;

    const monitor = createPcmStreamMonitor(stream, {
      onChunk: (pcm16, rms) => {
        if (cancelled) return;
        chunks.push(pcm16);
        totalSamples += pcm16.length;
        // Trim oldest samples beyond 25s window to bound memory
        while (chunks.length > 0 && totalSamples > MAX_LIVE_SAMPLES + TARGET_SAMPLE_RATE * 2) {
          const dropped = chunks.shift();
          if (dropped) totalSamples -= dropped.length;
        }

        const now = Date.now();
        if (rms > 0.012) {
          hasSpoken = true;
          lastSpeechAt = now;
          setAutoSendCountdownMs(null);
        }
        if (now - lastLevelUiAt >= 65) {
          lastLevelUiAt = now;
          setMicLevel(Math.min(1, rms * 10));
        }
      },
    });

    const transcribeTimer = setInterval(async () => {
      if (cancelled || inFlight || !hasSpoken) return;
      if (totalSamples < 4800 || totalSamples <= lastTranscribedSamples + 3200) return;

      const snapshotSamples = concatInt16Chunks(chunks, MAX_LIVE_SAMPLES);
      if (snapshotSamples.length === 0) return;

      inFlight = true;
      lastTranscribedSamples = totalSamples;
      setTranscribingLive(true);
      try {
        const res = await transcribeVoiceStream({
          pcm16_base64: int16ToBase64(snapshotSamples),
          sample_rate: TARGET_SAMPLE_RATE,
          mode: "live",
        });
        if (!cancelled && res.text && !userEditingRef.current) {
          const merged = mergeSeedAndLiveTranscript(wakeCommandSeedRef.current, res.text);
          if (merged) {
            setLiveTranscript(merged);
          }
        }
      } catch {
        // Live preview is best-effort; fallback audio attachment remains recorded
      } finally {
        inFlight = false;
        if (!cancelled) setTranscribingLive(false);
      }
    }, 650);

    const countdownTimer = setInterval(() => {
      if (cancelled) return;
      if (
        !wakeActivatedRef.current ||
        userEditingRef.current ||
        autoSendCancelledRef.current ||
        !hasSpoken ||
        inFlight ||
        !latestTranscriptRef.current.trim()
      ) {
        setAutoSendCountdownMs(null);
        return;
      }

      const silentMs = Date.now() - lastSpeechAt;
      if (silentMs < SILENCE_PRE_COUNTDOWN_MS) {
        setAutoSendCountdownMs(null);
        return;
      }

      const remaining = Math.max(0, SILENCE_PRE_COUNTDOWN_MS + AUTO_SEND_DURATION_MS - silentMs);
      setAutoSendCountdownMs(remaining);
      if (remaining === 0) {
        void submitRectifiedText(latestTranscriptRef.current);
      }
    }, 200);

    return () => {
      cancelled = true;
      clearInterval(transcribeTimer);
      clearInterval(countdownTimer);
      monitor.stop();
    };
  }, [state.kind, setLiveTranscript, submitRectifiedText]);

  // Real local passive wake-word listener ("Hey SAM") when idle and enabled
  useEffect(() => {
    if (!enableWakeWordListener || !wakeWordEnabled || state.kind !== "idle") {
      if (!wakeWordEnabled) setWakeListeningStatus("off");
      return;
    }
    if (typeof window === "undefined") return;

    const deps = browserRecorderDeps();
    if (!deps.getUserMedia) {
      setWakeListeningStatus("blocked");
      setWakeError("Microphone API is unavailable in this web view.");
      return;
    }

    let cancelled = false;
    let monitorHandle: { stop: () => void } | null = null;
    let stream: StreamLike | null = null;
    let inFlight = false;
    let speaking = false;
    let speechChunks = 0;
    let silenceChunks = 0;
    let lastCheckAt = 0;
    const ring: Int16Array[] = [];
    const MAX_RING_SAMPLES = Math.round(TARGET_SAMPLE_RATE * 2.5);
    let ringSamples = 0;

    const cleanup = () => {
      cancelled = true;
      monitorHandle?.stop();
      monitorHandle = null;
      if (stream) {
        for (const track of stream.getTracks()) {
          try {
            track.stop();
          } catch {
            // already stopped
          }
        }
        stream = null;
      }
    };

    void deps
      .getUserMedia({ audio: true })
      .then((micStream) => {
        if (cancelled) {
          for (const track of micStream.getTracks()) {
            try {
              track.stop();
            } catch {
              // ignore
            }
          }
          return;
        }
        stream = micStream;
        setWakeListeningStatus("active");
        setWakeError(null);

        monitorHandle = createPcmStreamMonitor(micStream as unknown as MediaStream, {
          onChunk: (pcm16, rms) => {
            if (cancelled) return;
            ring.push(pcm16);
            ringSamples += pcm16.length;
            while (ring.length > 0 && ringSamples > MAX_RING_SAMPLES) {
              const dropped = ring.shift();
              if (dropped) ringSamples -= dropped.length;
            }

            if (rms > 0.015) {
              speaking = true;
              speechChunks += 1;
              silenceChunks = 0;
            } else if (speaking) {
              silenceChunks += 1;
            }

            const now = Date.now();
            const speechDurationMs = (speechChunks * pcm16.length * 1000) / TARGET_SAMPLE_RATE;
            const shouldSpot =
              speaking &&
              !inFlight &&
              ringSamples >= TARGET_SAMPLE_RATE * 0.55 &&
              now - lastCheckAt >= 900 &&
              (silenceChunks >= 2 || speechDurationMs >= 1150);

            if (!shouldSpot) return;

            lastCheckAt = now;
            inFlight = true;
            const windowPcm = concatInt16Chunks(ring, MAX_RING_SAMPLES);
            const resetVoiceGate = silenceChunks >= 4;

            void transcribeVoiceStream({
              pcm16_base64: int16ToBase64(windowPcm),
              sample_rate: TARGET_SAMPLE_RATE,
              mode: "wake",
            })
              .then((res) => {
                if (cancelled) return;
                if (res.wake_detected) {
                  cleanup();
                  playWakeChime();
                  wakeActivatedRef.current = true;
                  userEditingRef.current = false;
                  autoSendCancelledRef.current = false;
                  const seed = res.command_text ? formatTranscript(res.command_text) : "";
                  wakeCommandSeedRef.current = seed;
                  setLiveTranscript(seed);
                  triggerWakeBanner();
                  controller.press();
                  return;
                }
                if (resetVoiceGate) {
                  speaking = false;
                  speechChunks = 0;
                  silenceChunks = 0;
                }
              })
              .catch(() => {
                if (resetVoiceGate) {
                  speaking = false;
                  speechChunks = 0;
                  silenceChunks = 0;
                }
              })
              .finally(() => {
                inFlight = false;
              });
          },
        });
      })
      .catch((err) => {
        if (cancelled) return;
        setWakeListeningStatus("blocked");
        setWakeError(describeMicError(err));
      });

    return cleanup;
  }, [enableWakeWordListener, wakeWordEnabled, state.kind, controller, setLiveTranscript, triggerWakeBanner]);

  // Heartbeat & external wake-event sync (tells Python voice daemon that Desktop owns the mic)
  const lastWakeTimestamp = useRef<number>(0);
  useEffect(() => {
    if (!enableWakeWordListener || !wakeWordEnabled || state.kind !== "idle") return;
    let active = true;
    const poll = async () => {
      if (!active) return;
      try {
        const base = isNative() ? (await runtimeApiBaseUrl()).replace(/\/$/, "") : "";
        const res = await fetch(`${base}/api/voice/wake-status?role=desktop`);
        if (!res.ok || !active) return;
        const data = await res.json();
        if (data.detected && data.timestamp > lastWakeTimestamp.current) {
          lastWakeTimestamp.current = data.timestamp;
          playWakeChime();
          wakeActivatedRef.current = true;
          wakeCommandSeedRef.current = "";
          setLiveTranscript("");
          triggerWakeBanner();
          controller.press();
        }
      } catch {
        // ignore
      }
    };
    void poll();
    const interval = setInterval(() => void poll(), 2500);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, [enableWakeWordListener, wakeWordEnabled, state.kind, controller, setLiveTranscript, triggerWakeBanner]);

  const value = useMemo<VoiceValue>(
    () => ({
      state,
      unavailableReason,
      status: statusText(state, { phase, taskMessage, slow }),
      shortStatus: shortStatus(state),
      micLabel: micLabel(state),
      press: pressMic,
      stop: controller.stop,
      dismissError: controller.dismissError,
      speakReplies,
      setSpeakReplies,
      audioConfig,
      setAudioConfig,
      speak: speakText,
      liveTranscript,
      setLiveTranscript,
      setTranscriptEditing,
      micLevel,
      transcribingLive,
      wakeWordEnabled,
      setWakeWordEnabled,
      wakeListeningStatus,
      wakeError,
      wakeWordDetected,
      clearWakeWordDetected,
      autoSendCountdownMs,
      cancelAutoSend,
      submitRectifiedText,
      notice,
      dismissNotice: () => setNotice(null),
    }),
    [
      state,
      unavailableReason,
      phase,
      taskMessage,
      slow,
      pressMic,
      controller,
      speakReplies,
      setSpeakReplies,
      audioConfig,
      setAudioConfig,
      speakText,
      liveTranscript,
      setLiveTranscript,
      setTranscriptEditing,
      micLevel,
      transcribingLive,
      wakeWordEnabled,
      setWakeWordEnabled,
      wakeListeningStatus,
      wakeError,
      wakeWordDetected,
      clearWakeWordDetected,
      autoSendCountdownMs,
      cancelAutoSend,
      submitRectifiedText,
      notice,
    ],
  );

  return <VoiceContext.Provider value={value}>{children}</VoiceContext.Provider>;
}

export function useVoice(): VoiceValue {
  const value = useContext(VoiceContext);
  if (!value) throw new Error("useVoice must be used within a VoiceProvider");
  return value;
}
