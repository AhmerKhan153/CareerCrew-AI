import type { RunResult } from "../result";
import type { RunStatus } from "../run";

interface Props {
  status: RunStatus;
  result: RunResult | null;
}

// Everything shown here was written by a model. React renders it as text, never as HTML.
export function ResultPanel({ status, result }: Props) {
  return (
    <section className="card">
      <h2>Result</h2>
      {result === null ? (
        <p className="muted">
          {status === "failed" ? "The run failed; there is no result." : "The result appears when the run has finished."}
        </p>
      ) : (
        <>
          <h3>Reworded lines ({result.changes.length})</h3>
          {result.changes.length === 0 ? (
            <p className="muted">No line was changed: nothing passed the Critic, or nothing needed rewording.</p>
          ) : (
            <ul className="changes">
              {result.changes.map((change) => (
                <li key={change.n}>
                  <span className="line-number">line {change.n}</span>
                  <p>{change.text}</p>
                  <p className="muted">{change.reason}</p>
                </li>
              ))}
            </ul>
          )}
          {result.docxFile !== null && (
            <p>
              Written to <code>{result.docxFile}</code> in the file store.
              {result.linesNotInFile.length > 0 && (
                <span className="problem">
                  {" "}
                  Not found in the file and left as they were: line {result.linesNotInFile.join(", ")}.
                </span>
              )}
            </p>
          )}
          <h3>Interview questions</h3>
          {result.questions === null ? (
            <p className="muted">The Interview Coach could not be asked.</p>
          ) : result.questions.length === 0 ? (
            <p className="muted">No gaps: the resume covered every requirement.</p>
          ) : (
            <ul className="changes">
              {result.questions.map((question, index) => (
                <li key={index}>
                  <span className="line-number">{question.gap}</span>
                  <p>{question.question}</p>
                  {question.listen_for ? <p className="muted">Listen for: {question.listen_for}</p> : null}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </section>
  );
}
