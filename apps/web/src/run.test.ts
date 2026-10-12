import { describe, expect, it } from "vitest";

import { applyEvent, emptyRun, isEnding, parseEvent, STEPS, type RunStreamEvent, type RunView } from "./run";

const TRACE = "0af7651916cd43dd8448eb211c80319c";

function after(...events: RunStreamEvent[]): RunView {
  return events.reduce(applyEvent, emptyRun());
}

function statusOf(view: RunView, id: string): string | undefined {
  return view.steps.find((step) => step.id === id)?.status;
}

const started: RunStreamEvent = { type: "RUN_STARTED", timestamp: 1000 };
const stepOn = (stepName: string, detail?: string): RunStreamEvent => ({
  type: "STEP_STARTED",
  stepName,
  timestamp: 2000,
  metadata: { detail, traceId: TRACE },
});
const stepOff = (stepName: string, detail?: string): RunStreamEvent => ({
  type: "STEP_FINISHED",
  stepName,
  timestamp: 3000,
  metadata: { detail, traceId: TRACE },
});

describe("a run before any event", () => {
  it("has the seven steps of the workflow, all waiting", () => {
    const view = emptyRun();

    expect(view.steps.map((step) => step.id)).toEqual(STEPS.map((step) => step.id));
    expect(view.steps.every((step) => step.status === "idle")).toBe(true);
    expect([view.status, view.attempts, view.timeline.length]).toEqual(["idle", 0, 0]);
  });
});

describe("applying events", () => {
  it("marks a step as running when it starts and done when it finishes", () => {
    const running = after(started, stepOn("reader"));
    const done = applyEvent(running, stepOff("reader"));

    expect([running.status, statusOf(running, "reader")]).toEqual(["running", "running"]);
    expect(statusOf(done, "reader")).toBe("done");
    expect(statusOf(done, "profile")).toBe("idle");
  });

  it("keeps the round and the trace of a step, and writes each event into the timeline", () => {
    const view = after(started, stepOn("critic", "round 2"));

    expect(view.steps.find((step) => step.id === "critic")).toMatchObject({
      detail: "round 2",
      traceId: TRACE,
    });
    expect(view.timeline.map((entry) => entry.text)).toEqual(["Run started", "Critic started"]);
    expect(view.timeline[1]).toMatchObject({ at: 2000, detail: "round 2", traceId: TRACE });
  });

  it("does not change the view it was given", () => {
    const before = after(started);
    const copy = JSON.stringify(before);

    applyEvent(before, stepOn("reader"));

    expect(JSON.stringify(before)).toBe(copy);
  });

  it("shows a finished run as finished", () => {
    const view = after(started, stepOn("reader"), stepOff("reader"), { type: "RUN_FINISHED" });

    expect(view.status).toBe("finished");
    expect(view.timeline.at(-1)?.text).toBe("Run finished");
  });

  it("leaves no step running when the run finished without that step's own end", () => {
    const view = after(started, stepOn("coach"), { type: "RUN_FINISHED" });

    expect([view.status, statusOf(view, "coach")]).toEqual(["finished", "done"]);
  });

  it("shows a failed run with its reason, and no step left running", () => {
    const view = after(started, stepOn("tailor", "round 1"), {
      type: "RUN_ERROR",
      message: "Could not reach the model: APITimeoutError",
    });

    expect([view.status, view.error]).toEqual(["failed", "Could not reach the model: APITimeoutError"]);
    expect(statusOf(view, "tailor")).toBe("idle");
    expect(view.timeline.at(-1)).toMatchObject({ kind: "error", text: "Run failed" });
  });

  it("starts another attempt without losing the steps that had finished", () => {
    const view = after(started, stepOn("reader"), stepOff("reader"), stepOn("profile"), started);

    expect([view.attempts, view.status]).toEqual([2, "running"]);
    expect([statusOf(view, "reader"), statusOf(view, "profile")]).toEqual(["done", "idle"]);
    expect(view.timeline.at(-1)?.text).toBe("Run started again (attempt 2)");
  });

  it("waits when the run asks for a decision and runs again when a step starts", () => {
    const waiting = after(started, stepOn("approve", "asking"), stepOff("approve", "asking"), {
      type: "CUSTOM",
      name: "approval_requested",
    });
    const resumed = applyEvent(waiting, stepOn("approve", "decided"));

    expect(waiting.status).toBe("waiting");
    expect(waiting.timeline.at(-1)?.text).toBe("Waiting for your decision");
    expect(isEnding({ type: "CUSTOM", name: "approval_requested" })).toBe(false);
    expect(resumed.status).toBe("running");
  });

  it("has an export step between approve and coach", () => {
    expect(STEPS.map((step) => step.id).slice(-3)).toEqual(["approve", "export", "coach"]);
  });

  it("notes a broken stream without calling the run failed", () => {
    const view = after(started, { type: "CUSTOM", name: "stream_error" });

    expect([view.streamBroken, view.status]).toEqual([true, "running"]);
  });

  it("ignores events it does not know and steps it does not have", () => {
    const view = after(started, { type: "TEXT_MESSAGE_START" }, stepOn("mystery"));

    expect(view.steps.every((step) => step.status === "idle")).toBe(true);
    expect(view.timeline.at(-1)?.text).toBe("mystery started");
  });
});

describe("the end of a stream", () => {
  it("is a finished run, a failed run or a broken stream, and nothing else", () => {
    expect(isEnding({ type: "RUN_FINISHED" })).toBe(true);
    expect(isEnding({ type: "RUN_ERROR" })).toBe(true);
    expect(isEnding({ type: "CUSTOM", name: "stream_error" })).toBe(true);
    expect(isEnding({ type: "CUSTOM", name: "something_else" })).toBe(false);
    expect(isEnding(stepOff("coach"))).toBe(false);
  });
});

describe("reading a line of the stream", () => {
  it("accepts an object with a type and refuses everything else", () => {
    expect(parseEvent('{"type":"STEP_STARTED","stepName":"reader"}')).toEqual({
      type: "STEP_STARTED",
      stepName: "reader",
    });
    expect(parseEvent("not json")).toBeNull();
    expect(parseEvent('"RUN_FINISHED"')).toBeNull();
    expect(parseEvent('{"stepName":"reader"}')).toBeNull();
    expect(parseEvent("null")).toBeNull();
  });
});
