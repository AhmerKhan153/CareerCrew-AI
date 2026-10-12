import type { TimelineEntry } from "../run";
import { TraceLink } from "./TraceLink";

function clock(at: number | null): string {
  return at === null ? "" : new Date(at).toLocaleTimeString();
}

export function Timeline({ entries }: { entries: TimelineEntry[] }) {
  return (
    <section className="card">
      <h2>Live timeline</h2>
      {entries.length === 0 ? (
        <p className="muted">Nothing yet. Events appear here as the Worker records them.</p>
      ) : (
        <ol className="timeline">
          {entries.map((entry, index) => (
            <li key={index} className={entry.kind}>
              <time>{clock(entry.at)}</time>
              <span>{entry.text}</span>
              {entry.detail !== "" && <span className="muted">{entry.detail}</span>}
              <TraceLink traceId={entry.traceId} />
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
