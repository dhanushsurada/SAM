import { StatusPill, type SamState } from "@/components/StatusPill";
import { ModeBadge } from "@/components/ModeBadge";
import { Card } from "@/components/Card";
import type { HealthStatus } from "@/api/types";

function overallState(health: HealthStatus | null, error: string | null): SamState {
  if (error) return "UNAVAILABLE";
  if (!health) return "UNVERIFIED";
  return health.status === "ok" ? "SUCCESS" : "WAITING";
}

export function SystemPulse({
  health,
  loading,
  error,
}: {
  health: HealthStatus | null;
  loading: boolean;
  error: string | null;
}) {
  const state = overallState(health, error);

  return (
    <Card className="h-full flex flex-col justify-between space-y-3">
      <div className="space-y-2.5">
        <div className="flex items-center justify-between gap-2 border-b border-line/40 pb-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-mute">System status</h2>
          <ModeBadge mode="live" />
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <StatusPill state={state} label={loading ? "Checking…" : undefined} live />
          {health?.active_task && <span className="font-mono-data text-xs text-mute">1 task running</span>}
        </div>
        {error && <p className="text-xs text-danger">{error}</p>}
      </div>
      {health && !error && (
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 font-mono text-[11px] text-mute/80 border-t border-line/40 pt-2">
          <span>Queue: {health.queue_depth} tasks</span>
          <span>Worker: {health.worker_alive ? "Active" : "Idle"}</span>
          <span>Vision: {health.vision_model_available ? "Ready" : "Off"}</span>
        </div>
      )}
    </Card>
  );
}
