import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { isRunId, submitDecision, watchRun } from "./api";
import type { RunView } from "./run";

// Stands in for the browser's EventSource: the test plays the server.
class FakeEventSource {
  static last: FakeEventSource;
  onmessage: ((message: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;

  constructor(public url: string) {
    FakeEventSource.last = this;
  }

  close(): void {
    this.closed = true;
  }

  send(event: object): void {
    this.onmessage?.({ data: JSON.stringify(event) });
  }
}

const RUN_ID = "0123456789abcdef0123456789abcdef";

function watch() {
  const views: RunView[] = [];
  const onEnd = vi.fn();
  const stop = watchRun(RUN_ID, (view) => views.push(view), onEnd);
  return { views, onEnd, stop, source: FakeEventSource.last };
}

beforeEach(() => vi.stubGlobal("EventSource", FakeEventSource));
afterEach(() => vi.unstubAllGlobals());

describe("watching a run", () => {
  it("opens the stream of that run and passes on the run after each event", () => {
    const { views, onEnd, source } = watch();

    source.send({ type: "RUN_STARTED" });
    source.send({ type: "STEP_STARTED", stepName: "reader" });

    expect(source.url).toBe(`/api/runs/${RUN_ID}/events`);
    expect(views.map((view) => view.status)).toEqual(["running", "running"]);
    expect(views[1]?.steps[0]?.status).toBe("running");
    expect([onEnd.mock.calls.length, source.closed]).toEqual([0, false]);
  });

  it("closes the stream and says so once when the run ends", () => {
    const { views, onEnd, source } = watch();

    source.send({ type: "RUN_STARTED" });
    source.send({ type: "RUN_FINISHED" });
    source.send({ type: "STEP_STARTED", stepName: "reader" });
    source.onerror?.();

    expect(source.closed).toBe(true);
    expect(onEnd).toHaveBeenCalledTimes(1);
    expect(views.at(-1)?.status).toBe("finished");
    expect(views).toHaveLength(2);
  });

  it("closes a stream that breaks, instead of letting the browser open it again", () => {
    const { views, onEnd, source } = watch();

    source.send({ type: "RUN_STARTED" });
    source.onerror?.();

    expect(source.closed).toBe(true);
    expect(views.at(-1)).toMatchObject({ streamBroken: true, status: "running" });
    expect(onEnd).toHaveBeenCalledTimes(1);
  });

  it("is silent after it was stopped: no update and no end for a run that was left", () => {
    const { views, onEnd, stop, source } = watch();

    stop();
    source.send({ type: "RUN_FINISHED" });
    source.onerror?.();

    expect(source.closed).toBe(true);
    expect(views).toEqual([]);
    expect(onEnd).not.toHaveBeenCalled();
  });

  it("ignores a line that is not an event", () => {
    const { views, source } = watch();

    source.onmessage?.({ data: "not json" });

    expect(views).toEqual([]);
  });
});

describe("a run ID", () => {
  it("is 32 lower-case hex characters and nothing else", () => {
    expect(isRunId(RUN_ID)).toBe(true);
    expect(isRunId(RUN_ID.toUpperCase())).toBe(false);
    expect(isRunId(`${RUN_ID}/../secrets`)).toBe(false);
    expect(isRunId("")).toBe(false);
  });
});

describe("sending a decision", () => {
  it("posts the rejected lines to the run's decision address", async () => {
    const fetched = vi.fn().mockResolvedValue({ ok: true, status: 202 });
    vi.stubGlobal("fetch", fetched);

    await submitDecision(RUN_ID, [4]);

    expect(fetched).toHaveBeenCalledWith(`/api/runs/${RUN_ID}/decision`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ rejected_lines: [4] }),
    });
  });

  it("says so when the run no longer waits, or the API fails", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 409 }));
    await expect(submitDecision(RUN_ID, [])).rejects.toThrow("no longer waiting");

    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: false, status: 503 }));
    await expect(submitDecision(RUN_ID, [])).rejects.toThrow("503");
  });
});
