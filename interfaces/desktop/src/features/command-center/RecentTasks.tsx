import { Link } from "react-router-dom";
import { StatusPill } from "@/components/StatusPill";
import { Card } from "@/components/Card";
import type { TaskRecord } from "@/api/types";
import { phaseToSamState } from "@/features/iqoo/phase";
import { useTaskLabel } from "@/features/voice/VoiceControls";

export function RecentTasks({
  tasks,
  onSelect,
}: {
  tasks: TaskRecord[];
  onSelect: (id: string) => void;
}) {
  const recent = [...tasks].reverse().slice(0, 5);
  const labelOf = useTaskLabel();

  return (
    <Card className="h-full flex flex-col space-y-3">
      <div className="shrink-0 flex items-center justify-between gap-2 border-b border-line/40 pb-2.5">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-mute">Recent tasks</h2>
        <Link to="/tasks" className="shrink-0 text-xs text-ember-text hover:underline">
          View all ({tasks.length})
        </Link>
      </div>

      {recent.length === 0 ? (
        <div className="flex-1 flex items-center justify-center py-6">
          <p className="text-center text-xs text-mute/70">
            No tasks dispatched yet. Run a prompt above or pick a quick action.
          </p>
        </div>
      ) : (
        <div className="flex-1 space-y-1">
          {recent.map((task) => (
            <button
              key={task.task_id}
              onClick={() => onSelect(task.task_id)}
              className="flex w-full items-center justify-between gap-2.5 rounded-lg px-2 py-1.5 text-left text-xs hover:bg-void/70 hover:border-line/60 border border-transparent transition-all cursor-pointer"
            >
              <div className="flex items-center gap-2 min-w-0 flex-1">
                <StatusPill state={phaseToSamState(task.status)} />
                {task.project_name && (
                  <span className="shrink-0 max-w-[100px] truncate rounded border border-line/60 bg-void/50 px-1.5 py-0.5 text-[10px] text-mute">
                    {task.project_name}
                  </span>
                )}
                <span className="min-w-0 flex-1 truncate text-ink font-medium">{labelOf(task)}</span>
              </div>
              <span className="shrink-0 font-mono text-[10px] text-mute/60">
                {task.task_id.slice(-6)}
              </span>
            </button>
          ))}
        </div>
      )}
    </Card>
  );
}
