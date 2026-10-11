import { Fragment } from "react";

import type { StepView } from "../run";
import { TraceLink } from "./TraceLink";

const STATUS_TEXT: Record<StepView["status"], string> = {
  idle: "waiting",
  running: "running",
  done: "done",
};

// The workflow as a row of boxes. Tailor and Critic form a loop: a rejected draft goes back.
export function RunGraph({ steps }: { steps: StepView[] }) {
  return (
    <section className="card">
      <h2>Run graph</h2>
      <ol className="graph">
        {steps.map((step, index) => (
          <Fragment key={step.id}>
            {index > 0 && (
              <li className="arrow" aria-hidden="true">
                {step.id === "critic" ? "⇄" : "→"}
              </li>
            )}
            <li className={`node ${step.status}`}>
              <strong>{step.label}</strong>
              <span>{STATUS_TEXT[step.status]}</span>
              {step.detail !== "" && <span className="muted">{step.detail}</span>}
              <TraceLink traceId={step.traceId} />
            </li>
          </Fragment>
        ))}
      </ol>
    </section>
  );
}
