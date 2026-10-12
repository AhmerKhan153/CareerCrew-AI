import { useEffect, useState } from "react";

import { fetchRun, isRunId, submitDecision, submitRun, watchRun } from "./api";
import { ApprovalPanel } from "./components/ApprovalPanel";
import { ResultPanel } from "./components/ResultPanel";
import { RunGraph } from "./components/RunGraph";
import { SubmitForm } from "./components/SubmitForm";
import { Timeline } from "./components/Timeline";
import { parseApproval, parseResult, type ProposedChange, type RunResult } from "./result";
import { emptyRun, type RunView } from "./run";

const STATUS_TEXT: Record<RunView["status"], string> = {
  idle: "Waiting for the Worker",
  running: "Running",
  waiting: "Waiting for your decision",
  finished: "Finished",
  failed: "Failed",
};

export function App() {
  const [runId, setRunId] = useState<string | null>(() => {
    const fromAddress = new URLSearchParams(window.location.search).get("run") ?? "";
    return isRunId(fromAddress) ? fromAddress : null;
  });
  const [view, setView] = useState<RunView>(emptyRun);
  const [result, setResult] = useState<RunResult | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [proposed, setProposed] = useState<ProposedChange[] | null>(null);

  // Follow the run's events while a run is chosen; stop when another is chosen or the page closes.
  useEffect(() => {
    if (runId === null) return;
    // Set when another run is chosen or the page closes: answers that arrive later belong to
    // a run that is no longer shown, and are dropped.
    let left = false;
    setView(emptyRun());
    setResult(null);
    setProblem(null);
    const stop = watchRun(runId, setView, () => {
      // The stream ended; the run's state says whether there is a result, or a run at all.
      fetchRun(runId)
        .then((state) => {
          if (left) return;
          if (state === null) setProblem("No such run.");
          else setResult(parseResult(state.result));
        })
        .catch(() => {
          if (!left) setProblem("The result could not be loaded.");
        });
    });
    return () => {
      left = true;
      stop();
    };
  }, [runId]);

  // When the run starts to wait, load what it asks; when it goes on, put the question away.
  const waiting = view.status === "waiting";
  useEffect(() => {
    if (runId === null || !waiting) {
      setProposed(null);
      return;
    }
    let left = false;
    fetchRun(runId)
      .then((state) => {
        if (!left) setProposed(parseApproval(state?.result));
      })
      .catch(() => {
        if (!left) setProblem("The proposed changes could not be loaded.");
      });
    return () => {
      left = true;
    };
  }, [runId, waiting]);

  const decide = async (rejectedLines: number[]): Promise<void> => {
    if (runId === null) return;
    setProblem(null);
    try {
      await submitDecision(runId, rejectedLines);
      setProposed(null); // the stream shows the run going on
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "The decision could not be sent.");
    }
  };

  const start = async (resumeFile: string, jobPosting: string): Promise<void> => {
    setProblem(null);
    try {
      choose(await submitRun(resumeFile, jobPosting));
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "The run could not be submitted.");
    }
  };

  const choose = (id: string): void => {
    window.history.replaceState(null, "", `?run=${id}`);
    setRunId(id);
  };

  return (
    <main>
      <header>
        <h1>Mission Control</h1>
        <p className="muted">Watch a CareerCrew run, step by step, as it happens.</p>
      </header>

      <SubmitForm onSubmit={start} onWatch={choose} />
      {problem !== null && <p className="problem">{problem}</p>}

      {runId !== null && (
        <>
          <section className="status">
            <span className={`pill ${view.status}`}>{STATUS_TEXT[view.status]}</span>
            <code>{runId}</code>
            {view.attempts > 1 && <span className="muted">attempt {view.attempts}</span>}
            {view.streamBroken && (
              <span className="problem">The live stream stopped; reload the page to reconnect.</span>
            )}
          </section>
          {view.error !== null && <p className="problem">{view.error}</p>}
          <RunGraph steps={view.steps} />
          {waiting && proposed !== null && <ApprovalPanel changes={proposed} onDecide={decide} />}
          <div className="columns">
            <Timeline entries={view.timeline} />
            <ResultPanel status={view.status} result={result} />
          </div>
        </>
      )}
    </main>
  );
}
