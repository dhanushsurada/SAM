import { FiFolder, FiLayers, FiX } from "react-icons/fi";
import { TERMINAL_PHASES, type TaskRecord } from "@/api/types";
import { StatusPill } from "@/components/StatusPill";
import { phaseLabel, phaseToSamState } from "./phase";
import { useTaskLabel } from "@/features/voice/VoiceControls";

export interface ParallelTasksBarProps {
  tasks: TaskRecord[];
  selectedTaskId: string | null;
  onSelect: (taskId: string) => void;
  onCancel: (taskId: string) => void;
}

export function ParallelTasksBar({
  tasks,
  selectedTaskId,
  onSelect,
  onCancel,
}: ParallelTasksBarProps) {
  const labelOf = useTaskLabel();
  const running = tasks.filter((t) => !TERMINAL_PHASES.has(t.status as never));
  if (running.length === 0) return null;

  return (
    <div className="rounded-xl border border-ember/30 bg-surface/85 p-3 space-y-2 shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
        <div className="flex items-center gap-2 font-medium text-ink">
          <FiLayers size={13} className="text-ember" />
          <span>
            Running simultaneously ({running.length} active)
          </span>
        </div>
        <span className="text-[11px] text-mute">
          Send another prompt or switch projects anytime — SAM executes up to 4 tasks in parallel.
        </span>
      </div>

      <div className="grid gap-2 sm:grid-cols-2">
        {running.map((task) => {
          const isSelected = task.task_id === selectedTaskId;
          return (
            <div
              key={task.task_id}
              onClick={() => onSelect(task.task_id)}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter" || e.key === " ") {
                  e.preventDefault();
                  onSelect(task.task_id);
                }
              }}
              className={`group flex items-center justify-between gap-2 rounded-lg border px-2.5 py-2 text-left text-xs transition-all cursor-pointer ${
                isSelected
                  ? "border-ember bg-ember/10 shadow-xs"
                  : "border-line/70 bg-void/40 hover:border-ember/40 hover:bg-surface"
              }`}
            >
              <div className="min-w-0 flex-1 space-y-1">
                <div className="flex items-center gap-1.5">
                  <StatusPill state={phaseToSamState(task.status)} label={phaseLabel(task.status)} live />
                  {task.project_name && (
                    <span className="inline-flex items-center gap-1 rounded bg-void/70 border border-line/60 px-1.5 py-0.5 text-[10px] font-medium text-ink truncate max-w-[120px]">
                      <FiFolder size={9} className="text-ember shrink-0" />
                      <span className="truncate">{task.project_name}</span>
                    </span>
                  )}
                </div>
                <p className="truncate font-medium text-ink">{labelOf(task)}</p>
              </div>
              <button
                type="button"
                onClick={(e) => {
                  e.stopPropagation();
                  onCancel(task.task_id);
                }}
                aria-label={`Cancel task ${task.task_id}`}
                title="Cancel this task"
                className="shrink-0 rounded p-1 text-mute hover:bg-danger/15 hover:text-danger transition-colors cursor-pointer"
              >
                <FiX size={13} />
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
