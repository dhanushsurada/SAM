import { useState } from "react";
import { Link } from "react-router-dom";
import {
  FiCamera,
  FiActivity,
  FiSun,
  FiCheckSquare,
  FiCpu,
  FiWifi,
} from "react-icons/fi";
import { useTaskSession } from "@/stores/taskSession";
import { useBrain } from "@/features/brain/useBrain";
import { useProfile } from "@/features/profile/ProfileContext";
import { TaskComposer } from "@/features/iqoo/TaskComposer";
import { ActiveTask } from "@/features/iqoo/ActiveTask";
import { ParallelTasksBar } from "@/features/iqoo/ParallelTasksBar";
import { SystemPulse } from "./SystemPulse";
import { BrainCard } from "./BrainCard";
import { RecentTasks } from "./RecentTasks";
import { ExecutiveBriefingCard } from "./ExecutiveBriefingCard";

const QUICK_ACTIONS = [
  {
    icon: FiSun,
    label: "Morning briefing",
    prompt: "Give me an executive morning briefing of my schedule, priority mail, and daily goals",
  },
  {
    icon: FiCheckSquare,
    label: "On my plate",
    prompt: "What's on my plate today? Check my notes and priorities",
  },
  {
    icon: FiCamera,
    label: "Take screenshot",
    prompt: "Take a verified screenshot of the current screen and save it to the Desktop",
  },
  {
    icon: FiActivity,
    label: "System health",
    prompt: "Check system CPU, memory, running processes and disk usage",
  },
];

export function CommandCenterPage() {
  const {
    selectedTask,
    events,
    streamError,
    submitting,
    submitError,
    submitTask,
    cancelling,
    cancelSelected,
    cancelTask,
    retrying,
    retrySelected,
    sessionTasks,
    selectTask,
    health,
    healthLoading,
    healthError,
  } = useTaskSession();
  const { status: brainStatus } = useBrain();
  const { profile } = useProfile();

  const [presetText, setPresetText] = useState("");

  const firstName = (profile.name || "there").split(" ")[0];
  const activeModel = brainStatus?.active_model || "Select model";
  const systemOnline = Boolean(health?.worker_alive);

  return (
    <div className="mx-auto max-w-4xl space-y-5 pb-12">
      {/* 1. Compact Header + Inline Status Pills */}
      <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0 flex-1">
          <h1 className="text-lg font-semibold tracking-tight text-ink">
            What can SAM help you with, {firstName}?
          </h1>
          <p className="text-xs text-mute">
            Run desktop tasks, ask questions, or monitor active workflows locally.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 shrink-0 text-xs">
          <Link
            to="/brain"
            className="flex items-center gap-1.5 h-7 rounded-full border border-line/70 bg-surface px-2.5 text-[11px] text-ink hover:border-ember/40 transition-colors"
            title="Switch active AI model"
          >
            <FiCpu size={12} className="text-ember shrink-0" />
            <span className="font-mono max-w-[160px] truncate">{activeModel}</span>
          </Link>
          <Link
            to="/connect"
            className="flex items-center gap-1.5 h-7 rounded-full border border-line/70 bg-surface px-2.5 text-[11px] text-mute hover:text-ink hover:border-ember/40 transition-colors"
            title="Manage phones, WhatsApp, Telegram & Siri"
          >
            <FiWifi size={12} className={systemOnline ? "text-success shrink-0" : "text-warn shrink-0"} />
            <span>Connect &amp; Bridges</span>
          </Link>
        </div>
      </div>

      {/* 2. Primary Task Composer — Hero Focus Above the Fold */}
      <div className="space-y-2.5">
        <TaskComposer
          onSubmit={submitTask}
          submitting={submitting}
          presetText={presetText}
          onClearPreset={() => setPresetText("")}
        />

        {submitError && (
          <div className="rounded-lg border border-danger/30 bg-danger/10 p-3 text-xs text-danger font-medium">
            {submitError}
          </div>
        )}

        {/* 3. Clean 1-Row Quick Action Pills */}
        <div className="flex flex-wrap items-center gap-2">
          {QUICK_ACTIONS.map((action) => {
            const Icon = action.icon;
            return (
              <button
                key={action.label}
                type="button"
                onClick={() => setPresetText(action.prompt)}
                className="flex items-center gap-1.5 rounded-full border border-line/70 bg-surface/80 px-3 py-1 text-xs text-mute hover:border-ember/40 hover:bg-surface hover:text-ink transition-colors cursor-pointer"
              >
                <Icon size={12} className="text-ember" />
                <span>{action.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* 4. Simultaneous Running Tasks Strip + Selected Active Task Card */}
      <ParallelTasksBar
        tasks={sessionTasks}
        selectedTaskId={selectedTask?.task_id ?? null}
        onSelect={selectTask}
        onCancel={(id) => void cancelTask(id)}
      />

      {selectedTask && (
        <ActiveTask
          key={selectedTask.task_id}
          task={selectedTask}
          events={events}
          streamError={streamError}
          onCancel={cancelSelected}
          onRetry={retrySelected}
          onEditAndResubmit={(instruction) => void submitTask({ instruction, input_type: "text", attachments: [] })}
          cancelling={cancelling}
          retrying={retrying}
        />
      )}

      {/* 5. Secondary Overview Grid Below */}
      <div className="grid gap-4 grid-cols-1 md:grid-cols-2 md:items-stretch">
        <RecentTasks tasks={sessionTasks} onSelect={selectTask} />
        <ExecutiveBriefingCard onRunTask={(prompt) => setPresetText(prompt)} />
      </div>

      <div className="grid gap-4 grid-cols-1 md:grid-cols-2 md:items-stretch">
        <SystemPulse health={health} loading={healthLoading} error={healthError} />
        <BrainCard />
      </div>
    </div>
  );
}
