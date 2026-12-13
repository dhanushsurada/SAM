import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { FiMic, FiSend, FiX, FiEdit3 } from "react-icons/fi";
import { useVoice } from "./VoiceProvider";
import { Button } from "@/components/Button";

const WAVE_WEIGHTS = [0.45, 0.8, 1.0, 0.7, 0.95, 0.65, 0.4];

export function VoiceListeningOverlay() {
  const {
    state,
    liveTranscript,
    setLiveTranscript,
    setTranscriptEditing,
    micLevel,
    transcribingLive,
    wakeWordDetected,
    autoSendCountdownMs,
    cancelAutoSend,
    submitRectifiedText,
    press,
    stop,
  } = useVoice();

  const [isEditing, setIsEditing] = useState(false);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const isListening = state.kind === "listening" || state.kind === "starting" || wakeWordDetected;

  useEffect(() => {
    if (!isListening) {
      setIsEditing(false);
    }
  }, [isListening]);

  useEffect(() => {
    if (isListening && inputRef.current && !isEditing) {
      // Auto scroll to end of live transcript as speech streams in
      inputRef.current.scrollTop = inputRef.current.scrollHeight;
    }
  }, [liveTranscript, isListening, isEditing]);

  if (!isListening) return null;

  const handleSend = async () => {
    if (liveTranscript.trim()) {
      await submitRectifiedText(liveTranscript.trim());
    } else {
      press(); // Fallback to sending recorded audio directly
    }
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void handleSend();
    } else if (e.key === "Escape") {
      e.preventDefault();
      stop();
    }
  };

  const countdownSec = autoSendCountdownMs !== null ? (autoSendCountdownMs / 1000).toFixed(1) : null;

  return (
    <aside
      aria-label="Voice input and real-time transcription"
      className="fixed inset-x-0 bottom-6 z-50 flex justify-center px-4 pointer-events-none animate-sam-slide-up"
    >
      <div
        className={`pointer-events-auto relative w-full max-w-xl overflow-hidden rounded-2xl border bg-surface/95 p-4 shadow-2xl backdrop-blur-2xl text-ink transition-all duration-300 ${
          wakeWordDetected
            ? "border-ember ring-2 ring-ember/40 shadow-[0_0_36px_rgba(var(--sam-ember),0.25)]"
            : "border-ember/50 ring-1 ring-ember/20"
        }`}
      >
        {wakeWordDetected && (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-0 top-0 h-0.5 bg-gradient-to-r from-transparent via-ember to-transparent animate-pulse"
          />
        )}

        {/* Top Header Bar */}
        <div className="flex items-center justify-between gap-2 border-b border-line/40 pb-2.5 mb-2.5">
          <div className="flex items-center gap-2.5 min-w-0 flex-1">
            {/* Animated Pulsing Soundwave / Mic Badge */}
            <div className="relative flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-ember/15 border border-ember/40 text-ember-text">
              <span
                className={`absolute -inset-1 rounded-xl bg-ember/35 ${
                  wakeWordDetected ? "animate-ping opacity-80" : "animate-ping opacity-45"
                }`}
              />
              <FiMic size={15} className="relative z-10 animate-pulse" />
            </div>

            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold text-ink flex items-center gap-1.5 truncate">
                  <span className="h-2 w-2 shrink-0 rounded-full bg-ember animate-pulse shadow-[0_0_8px_rgb(var(--sam-ember)/0.8)]" />
                  <span className="truncate">
                    {wakeWordDetected ? "Hey SAM Activated · Listening" : "SAM is Listening..."}
                  </span>
                </span>
                <span className="shrink-0 rounded bg-ember/10 border border-ember/20 px-1.5 py-0.5 text-[9px] font-mono text-ember-text uppercase tracking-wider flex items-center gap-1">
                  {transcribingLive && <span className="h-1.5 w-1.5 rounded-full bg-ember animate-ping" />}
                  Live STT
                </span>
              </div>
              <p className="text-[11px] text-mute truncate">
                {countdownSec
                  ? `Auto-sending in ${countdownSec}s — click below to edit or pause`
                  : "Transcribing simultaneously. Click below anytime to rectify."}
              </p>
            </div>
          </div>

          {/* Reactive Soundwave Bars Visualizer */}
          <div className="hidden sm:flex shrink-0 items-center gap-1 px-2 h-6" aria-hidden="true">
            {WAVE_WEIGHTS.map((weight, idx) => {
              const level = Math.max(0.18, Math.min(1, micLevel * weight + (state.kind === "listening" ? 0.14 : 0.08)));
              const heightPx = Math.round(6 + level * 18);
              return (
                <span
                  key={idx}
                  style={{ height: `${heightPx}px` }}
                  className="w-1 bg-ember rounded-full transition-[height] duration-75"
                />
              );
            })}
          </div>

          <button
            type="button"
            onClick={stop}
            className="shrink-0 rounded-lg p-1 text-mute hover:bg-void hover:text-ink transition-colors"
            aria-label="Cancel listening"
            title="Cancel (Esc)"
          >
            <FiX size={16} />
          </button>
        </div>

        {/* Real-Time Live Transcript Input (Directly Editable / Rectifiable) */}
        <div className="relative rounded-xl border border-line/60 bg-void/70 p-2.5 transition-all focus-within:border-ember focus-within:ring-1 focus-within:ring-ember/30">
          <textarea
            ref={inputRef}
            rows={3}
            value={liveTranscript}
            onChange={(e) => {
              setIsEditing(true);
              setTranscriptEditing(true);
              setLiveTranscript(e.target.value);
            }}
            onFocus={() => {
              setIsEditing(true);
              setTranscriptEditing(true);
            }}
            onClick={() => {
              cancelAutoSend();
            }}
            onKeyDown={handleKeyDown}
            placeholder="Listening... speak now. Words will appear live here..."
            className="w-full min-h-[60px] max-h-36 overflow-y-auto resize-none bg-transparent text-sm text-ink placeholder:text-mute/60 focus:outline-none leading-relaxed"
          />

          {isEditing && (
            <span className="absolute right-2 bottom-2 flex items-center gap-1 text-[10px] text-ember-text bg-surface/90 px-1.5 py-0.5 rounded border border-ember/20 shadow-xs pointer-events-none">
              <FiEdit3 size={10} /> Editing / Rectifying
            </span>
          )}
        </div>

        {/* Bottom Actions & Shortcuts */}
        <div className="flex flex-wrap items-center justify-between gap-2 pt-2.5 mt-2 border-t border-line/30">
          <div className="flex items-center gap-2 text-[10px] text-mute font-mono">
            <span>↵ Enter to send</span>
            <span>·</span>
            <span>Esc to cancel</span>
          </div>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={stop}
              className="text-xs h-7 px-2.5 text-mute hover:text-ink"
            >
              Cancel
            </Button>

            <Button
              type="button"
              variant="primary"
              size="sm"
              onClick={handleSend}
              className="text-xs h-7 px-3 flex items-center gap-1.5 shadow-sm"
            >
              <FiSend size={11} />
              <span>Send Command</span>
            </Button>
          </div>
        </div>
      </div>
    </aside>
  );
}
