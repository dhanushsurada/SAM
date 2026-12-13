import { useState, useEffect } from "react";
import { FiSun, FiCheckSquare, FiCalendar, FiMail, FiClock, FiPlay } from "react-icons/fi";
import { Card } from "@/components/Card";
import { isNative, runtimeApiBaseUrl } from "@/lib/native";

interface BriefingData {
  greeting: string;
  date: string;
  events: Array<{ title: string; start: string; is_virtual: boolean }>;
  urgent_emails: Array<{ subject: string; sender: string; is_urgent: boolean }>;
  notes_tasks: string[];
  recommendations: string[];
  next_meeting_prep?: string;
}

export function ExecutiveBriefingCard({ onRunTask }: { onRunTask?: (prompt: string) => void }) {
  const [activeTab, setActiveTab] = useState<"briefing" | "plate">("briefing");
  const [briefing, setBriefing] = useState<BriefingData | null>(null);
  const [unavailable, setUnavailable] = useState(false);

  useEffect(() => {
    let mounted = true;
    async function loadBriefing() {
      try {
        const base = isNative() ? (await runtimeApiBaseUrl()).replace(/\/$/, "") : "";
        const res = await fetch(`${base}/api/briefing`);
        if (res.ok) {
          const data = await res.json();
          if (mounted) {
            setBriefing(data);
            setUnavailable(false);
          }
          return;
        }
        if (mounted) setUnavailable(true);
      } catch {
        if (mounted) setUnavailable(true);
      }
    }
    void loadBriefing();
    return () => {
      mounted = false;
    };
  }, []);

  return (
    <Card className="h-full flex flex-col space-y-3 border-line/80 bg-surface/90">
      {/* Header */}
      <div className="shrink-0 flex flex-wrap items-center justify-between gap-2 border-b border-line/40 pb-2.5">
        <div className="flex items-center gap-2 min-w-0">
          <div className="flex h-6 w-6 shrink-0 items-center justify-center rounded-md bg-amber-500/10 text-amber-500">
            <FiSun size={13} />
          </div>
          <div className="min-w-0">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-mute">Daily Briefing</h2>
            <span className="text-[11px] text-ink/80 block truncate">
              {briefing?.date || new Date().toLocaleDateString("en-US", { weekday: "long", month: "short", day: "numeric" })}
            </span>
          </div>
        </div>

        <div className="shrink-0 flex items-center gap-1 rounded-lg bg-void/60 p-0.5 border border-line/50 text-xs">
          <button
            type="button"
            onClick={() => setActiveTab("briefing")}
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition-colors cursor-pointer ${
              activeTab === "briefing" ? "bg-surface text-ink" : "text-mute hover:text-ink"
            }`}
          >
            <FiCalendar size={11} />
            <span>Agenda</span>
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("plate")}
            className={`flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium transition-colors cursor-pointer ${
              activeTab === "plate" ? "bg-surface text-ink" : "text-mute hover:text-ink"
            }`}
          >
            <FiCheckSquare size={11} />
            <span>Notes</span>
            {briefing?.notes_tasks && briefing.notes_tasks.length > 0 && (
              <span className="rounded-full bg-ember/20 px-1.5 text-[10px] font-semibold text-ember-text">
                {briefing.notes_tasks.length}
              </span>
            )}
          </button>
        </div>
      </div>

      {unavailable && !briefing ? (
        <div className="py-3 text-xs text-mute space-y-2">
          <p>Connect SAM Core to view your local calendar events, notes, and urgent mail.</p>
          {onRunTask && (
            <button
              type="button"
              onClick={() => onRunTask("Give me my morning briefing")}
              className="inline-flex items-center gap-1 text-xs font-medium text-ember-text hover:underline cursor-pointer"
            >
              <FiPlay size={11} /> Run Morning Briefing
            </button>
          )}
        </div>
      ) : activeTab === "briefing" ? (
        <div className="space-y-2.5">
          {!briefing?.events || briefing.events.length === 0 ? (
            <p className="text-xs text-mute py-1">No scheduled events today.</p>
          ) : (
            <div className="space-y-1">
              {briefing.events.map((ev, idx) => (
                <div
                  key={idx}
                  className="flex items-center justify-between gap-2 rounded-lg border border-line/40 bg-void/40 px-2.5 py-1.5 text-xs"
                >
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <FiClock size={11} className="text-mute shrink-0" />
                    <span className="shrink-0 font-mono text-[11px] text-ink font-medium">{ev.start}</span>
                    <span className="min-w-0 flex-1 truncate text-ink">{ev.title}</span>
                  </div>
                  {ev.is_virtual && (
                    <span className="rounded bg-sky-500/10 px-1.5 py-0.5 text-[10px] text-sky-400 shrink-0">
                      Virtual
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}

          {briefing?.urgent_emails && briefing.urgent_emails.length > 0 && (
            <div className="space-y-1 pt-1">
              <span className="text-[11px] font-medium text-mute">Priority Mail</span>
              {briefing.urgent_emails.map((m, idx) => (
                <div
                  key={idx}
                  className="flex items-center justify-between gap-2 rounded-lg border border-line/40 bg-void/40 px-2.5 py-1.5 text-xs"
                >
                  <div className="flex items-center gap-2 min-w-0 flex-1">
                    <FiMail size={11} className="text-amber-500 shrink-0" />
                    <span className="shrink-0 max-w-[110px] font-medium text-ink truncate">{m.sender}</span>
                    <span className="min-w-0 flex-1 text-mute truncate">{m.subject}</span>
                  </div>
                  {m.is_urgent && (
                    <span className="rounded bg-rose-500/10 px-1.5 py-0.5 text-[10px] text-rose-400 shrink-0">
                      Urgent
                    </span>
                  )}
                </div>
              ))}
            </div>
          )}

          {onRunTask && (
            <div className="pt-1 flex justify-end">
              <button
                type="button"
                onClick={() => onRunTask("Give me my full morning briefing and today's priorities")}
                className="inline-flex items-center gap-1 text-[11px] font-medium text-ember-text hover:underline cursor-pointer"
              >
                <FiPlay size={10} /> Refresh full briefing
              </button>
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-2">
          {!briefing?.notes_tasks || briefing.notes_tasks.length === 0 ? (
            <p className="text-xs text-mute py-1">No pending items in your daily notes.</p>
          ) : (
            <div className="space-y-1.5">
              {briefing.notes_tasks.map((task, idx) => (
                <div
                  key={idx}
                  className="flex items-start gap-2 rounded-lg border border-line/40 bg-void/40 p-2 text-xs"
                >
                  <FiCheckSquare size={12} className="mt-0.5 text-ember shrink-0" />
                  <span className="text-ink leading-relaxed">{task}</span>
                </div>
              ))}
            </div>
          )}
          {briefing?.recommendations && briefing.recommendations.length > 0 && (
            <p className="rounded-lg border border-line/40 bg-void/30 p-2 text-[11px] text-mute">
              <strong className="text-ink">Tip:</strong> {briefing.recommendations[0]}
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
