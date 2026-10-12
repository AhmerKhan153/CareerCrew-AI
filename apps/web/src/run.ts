// What the page knows about one run, and how each AG-UI event changes it.
// Pure functions only: no network and no React, so they can be tested on their own.

import { EventType } from "@ag-ui/core";

export type StepStatus = "idle" | "running" | "done";
export type RunStatus = "idle" | "running" | "waiting" | "finished" | "failed";

export interface StepView {
  id: string;
  label: string;
  status: StepStatus;
  detail: string;
  traceId: string | null;
}

export interface TimelineEntry {
  at: number | null;
  text: string;
  detail: string;
  traceId: string | null;
  kind: "run" | "step" | "error";
}

export interface RunView {
  status: RunStatus;
  attempts: number;
  steps: StepView[];
  timeline: TimelineEntry[];
  error: string | null;
  streamBroken: boolean;
}

// One event as it arrives from `GET /runs/{id}/events`: the AG-UI fields this page reads.
export interface RunStreamEvent {
  type: string;
  stepName?: string;
  message?: string;
  name?: string;
  timestamp?: number;
  metadata?: { detail?: string; traceId?: string };
}

// The workflow's steps, in the order they run.
export const STEPS: ReadonlyArray<{ id: string; label: string }> = [
  { id: "reader", label: "Reader" },
  { id: "profile", label: "Profile" },
  { id: "match", label: "Match" },
  { id: "tailor", label: "Tailor" },
  { id: "critic", label: "Critic" },
  { id: "approve", label: "Approve" },
  { id: "export", label: "Export" },
  { id: "coach", label: "Coach" },
];

export const STREAM_ERROR = "stream_error";
export const APPROVAL_REQUESTED = "approval_requested";

export function emptyRun(): RunView {
  return {
    status: "idle",
    attempts: 0,
    steps: STEPS.map((step) => ({ ...step, status: "idle", detail: "", traceId: null })),
    timeline: [],
    error: null,
    streamBroken: false,
  };
}

/** The run as it looks after `event`. Returns a new object; `view` is not changed. */
export function applyEvent(view: RunView, event: RunStreamEvent): RunView {
  const at = event.timestamp ?? null;
  const detail = event.metadata?.detail ?? "";
  const traceId = event.metadata?.traceId ?? null;
  const entry = (text: string, kind: TimelineEntry["kind"]): TimelineEntry => ({
    at,
    text,
    detail,
    traceId,
    kind,
  });

  switch (event.type) {
    case EventType.RUN_STARTED: {
      // A run that is delivered again starts another attempt: what finished stays finished,
      // and a step that was still running is not running any more.
      const attempts = view.attempts + 1;
      return {
        ...view,
        status: "running",
        attempts,
        error: null,
        steps: view.steps.map((step) =>
          step.status === "running" ? { ...step, status: "idle" } : step,
        ),
        timeline: [
          ...view.timeline,
          entry(attempts === 1 ? "Run started" : `Run started again (attempt ${attempts})`, "run"),
        ],
      };
    }
    case EventType.STEP_STARTED:
    case EventType.STEP_FINISHED: {
      const started = event.type === EventType.STEP_STARTED;
      const label = labelOf(event.stepName);
      return {
        ...view,
        // A step that starts while the run waited means the owner's decision has arrived.
        status: started && view.status === "waiting" ? "running" : view.status,
        steps: view.steps.map((step) =>
          step.id === event.stepName
            ? { ...step, status: started ? "running" : "done", detail, traceId }
            : step,
        ),
        timeline: [...view.timeline, entry(`${label} ${started ? "started" : "finished"}`, "step")],
      };
    }
    case EventType.RUN_FINISHED:
      return {
        ...view,
        status: "finished",
        // An ending the API made up from the run's state can come before a step's own end.
        steps: view.steps.map((step) =>
          step.status === "running" ? { ...step, status: "done" } : step,
        ),
        timeline: [...view.timeline, entry("Run finished", "run")],
      };
    case EventType.RUN_ERROR: {
      const error = event.message ?? "The run failed.";
      return {
        ...view,
        status: "failed",
        error,
        steps: view.steps.map((step) =>
          step.status === "running" ? { ...step, status: "idle" } : step,
        ),
        timeline: [...view.timeline, { at, text: "Run failed", detail: error, traceId, kind: "error" }],
      };
    }
    case EventType.CUSTOM:
      if (event.name === STREAM_ERROR) return { ...view, streamBroken: true };
      if (event.name === APPROVAL_REQUESTED) {
        return {
          ...view,
          status: "waiting",
          timeline: [...view.timeline, entry("Waiting for your decision", "run")],
        };
      }
      return view;
    default:
      return view;
  }
}

/** Whether nothing more will arrive for this run on this stream. */
export function isEnding(event: RunStreamEvent): boolean {
  return (
    event.type === EventType.RUN_FINISHED ||
    event.type === EventType.RUN_ERROR ||
    (event.type === EventType.CUSTOM && event.name === STREAM_ERROR)
  );
}

/** One line of the stream as an event, or null when it is not one. */
export function parseEvent(data: string): RunStreamEvent | null {
  try {
    const value: unknown = JSON.parse(data);
    if (typeof value === "object" && value !== null && typeof (value as RunStreamEvent).type === "string") {
      return value as RunStreamEvent;
    }
  } catch {
    // Not JSON: not an event.
  }
  return null;
}

function labelOf(stepName: string | undefined): string {
  return STEPS.find((step) => step.id === stepName)?.label ?? stepName ?? "A step";
}
