import { useState } from "react";

import type { ProposedChange } from "../result";

interface Props {
  changes: ProposedChange[];
  onDecide: (rejectedLines: number[]) => Promise<void>;
}

// The run waits here until its owner decides. Both wordings are shown as text, never as HTML:
// one is from the resume and the other from a model.
export function ApprovalPanel({ changes, onDecide }: Props) {
  const [rejected, setRejected] = useState<ReadonlySet<number>>(new Set());
  const [busy, setBusy] = useState(false);

  const toggle = (n: number): void => {
    const next = new Set(rejected);
    if (next.has(n)) next.delete(n);
    else next.add(n);
    setRejected(next);
  };

  const send = async (): Promise<void> => {
    setBusy(true);
    try {
      await onDecide([...rejected].sort((a, b) => a - b));
    } finally {
      setBusy(false);
    }
  };

  const accepted = changes.length - rejected.size;
  return (
    <section className="card approval">
      <h2>Your decision</h2>
      <p className="muted">
        The Critic supports these changes. Untick the ones you do not want; the rest go into the file.
      </p>
      <ul className="changes">
        {changes.map((change) => (
          <li key={change.n} className={rejected.has(change.n) ? "rejected" : ""}>
            <label className="choice">
              <input
                type="checkbox"
                checked={!rejected.has(change.n)}
                onChange={() => toggle(change.n)}
                disabled={busy}
              />
              <span className="line-number">line {change.n}</span>
            </label>
            <p className="was">{change.original || "(the original line is not available)"}</p>
            <p className="becomes">{change.text}</p>
            <p className="muted">{change.reason}</p>
          </li>
        ))}
      </ul>
      <button type="button" onClick={send} disabled={busy}>
        {busy ? "Sending…" : `Accept ${accepted} of ${changes.length} and continue`}
      </button>
    </section>
  );
}
