import { PageHeader } from "@/components/PageHeader";
import { useTaskSession } from "@/stores/taskSession";
import { TaskComposer } from "@/features/iqoo/TaskComposer";
import { ActiveTask } from "@/features/iqoo/ActiveTask";
import { ParallelTasksBar } from "@/features/iqoo/ParallelTasksBar";
import { SessionTaskList } from "@/features/iqoo/SessionTaskList";
import { LifecycleStrip } from "./LifecycleStrip";

/**
 * SAM's general task console: give SAM something to do, watch it move from
 * request to outcome, cancel or retry it. It says nothing about the
 * browser or the phone because neither defines a task — a task is whatever
 * the ReAct loop runs, and it reaches for desktop control, vision, the
 * browser or the terminal as the work needs (see Hands).
 *
 * Same session store as Command Center and the iQOO workspace, so a task
 * started anywhere shows up here.
 */
export function TasksPage() {
  const {
    sessionTasks,
    selectedTaskId,
    selectedTask,
    selectTask,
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
  } = useTaskSession();

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <PageHeader
        title="Tasks"
        mode="live"
        description="Dispatch one or multiple tasks simultaneously across projects and monitor them in parallel."
      />

      <TaskComposer onSubmit={submitTask} submitting={submitting} />
      {submitError && <p className="text-xs text-danger">{submitError}</p>}

      <ParallelTasksBar
        tasks={sessionTasks}
        selectedTaskId={selectedTaskId}
        onSelect={selectTask}
        onCancel={(id) => void cancelTask(id)}
      />

      <div className="grid gap-4 grid-cols-1 md:grid-cols-[280px_1fr] transition-all duration-300">
        <SessionTaskList tasks={sessionTasks} selectedId={selectedTaskId} onSelect={selectTask} />

        <div className="space-y-3 min-w-0">
          {selectedTask ? (
            <>
              <LifecycleStrip events={events} status={selectedTask.status} />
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
            </>
          ) : (
            <p className="rounded-lg border border-dashed border-line px-4 py-10 text-center text-sm text-mute">
              Send SAM a task above, or pick one from the list to follow it.
            </p>
          )}
          <p className="text-xs text-mute">
            Tasks dispatched from the mobile companion, WhatsApp/Telegram bridges, or desktop execute in the unified pipeline.
          </p>
        </div>
      </div>
    </div>
  );
}
