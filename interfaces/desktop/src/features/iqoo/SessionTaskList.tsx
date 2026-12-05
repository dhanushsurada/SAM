import { FiChevronRight } from "react-icons/fi";
import { StatusPill } from "@/components/StatusPill";
import type { TaskRecord } from "@/api/types";
import { phaseToSamState } from "./phase";
import { useTaskLabel } from "@/features/voice/VoiceControls";

export function SessionTaskList({
  tasks,
  selectedId,
  onSelect,
}: {
  tasks: TaskRecord[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const labelOf = useTaskLabel();
  if (tasks.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-line px-4 py-6 text-center text-xs text-mute">
        No tasks yet this session.
      </p>
    );
  }

  return (
    <div className="space-y-1">
      <p className="px-1 font-mono-data text-[10px] uppercase tracking-wider text-mute/70">
        Session Activity ({tasks.length})
      </p>
      {[...tasks].reverse().map((task) => (
        <button
          key={task.task_id}
          onClick={() => onSelect(task.task_id)}
          className={`flex w-full items-center gap-2 rounded-md border px-2.5 py-2 text-left text-xs transition-colors duration-[var(--sam-motion-fast)] ${
            selectedId === task.task_id
              ? "border-ember/30 bg-ember/5"
              : "border-transparent hover:border-line hover:bg-surface"
          }`}
        >
          <StatusPill state={phaseToSamState(task.status)} />
          {task.project_name && (
            <span className="shrink-0 rounded border border-line/60 bg-void/50 px-1 py-0.5 text-[9px] text-mute max-w-[70px] truncate">
              {task.project_name}
            </span>
          )}
          <span className="min-w-0 flex-1 truncate text-ink">{labelOf(task)}</span>
          <FiChevronRight size={12} className="shrink-0 text-mute" />
        </button>
      ))}
    </div>
  );
}
