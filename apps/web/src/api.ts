// The three calls the page makes. All go to `/api`, which the dev server passes on to the API.

import { applyEvent, emptyRun, isEnding, parseEvent, type RunView } from "./run";

export interface RunState {
  run_id: string;
  status: string;
  result: string | null;
  error: string | null;
}

const RUN_ID = /^[0-9a-f]{32}$/;

export function isRunId(value: string): boolean {
  return RUN_ID.test(value);
}

export async function submitRun(resumeFile: string, jobPosting: string): Promise<string> {
  const response = await fetch("/api/runs", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ resume_file: resumeFile, job_posting: jobPosting }),
  });
  if (!response.ok) {
    throw new Error(response.status === 422 ? "The API refused the input (check both fields)." : `The API answered ${response.status}.`);
  }
  const accepted = (await response.json()) as { run_id: string };
  return accepted.run_id;
}

/** Send the owner's decision on a waiting run: every change not rejected is accepted. */
export async function submitDecision(runId: string, rejectedLines: number[]): Promise<void> {
  const response = await fetch(`/api/runs/${runId}/decision`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ rejected_lines: rejectedLines }),
  });
  if (response.status === 409) throw new Error("This run is no longer waiting for a decision.");
  if (!response.ok) throw new Error(`The API answered ${response.status}.`);
}

export async function fetchRun(runId: string): Promise<RunState | null> {
  const response = await fetch(`/api/runs/${runId}`);
  if (response.status === 404) return null;
  if (!response.ok) throw new Error(`The API answered ${response.status}.`);
  return (await response.json()) as RunState;
}

/**
 * Follow a run's events. `onChange` gets the run as it looks after each event; `onEnd` is
 * called once, when the run has ended or the stream broke. Returns a function that stops
 * watching; after it is called, neither callback is called again.
 */
export function watchRun(runId: string, onChange: (view: RunView) => void, onEnd: () => void): () => void {
  // EventSource is the browser's own client for server-sent events: it keeps one HTTP
  // response open and hands over each message as it arrives.
  const source = new EventSource(`/api/runs/${runId}/events`);
  let view = emptyRun();
  let open = true;
  const close = (): void => {
    open = false;
    source.close(); // or the browser would open the stream again as soon as it closes
  };
  source.onmessage = (message: MessageEvent<string>) => {
    if (!open) return;
    const event = parseEvent(message.data);
    if (event === null) return;
    view = applyEvent(view, event);
    onChange(view);
    if (isEnding(event)) {
      close();
      onEnd();
    }
  };
  source.onerror = () => {
    if (!open) return;
    view = { ...view, streamBroken: true };
    onChange(view);
    close();
    onEnd();
  };
  return close;
}
