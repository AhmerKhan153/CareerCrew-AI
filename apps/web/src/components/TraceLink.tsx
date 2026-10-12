// Where a trace can be looked at: the Aspire Dashboard locally. Set VITE_TRACE_URL to change it.
const TRACE_URL: string = import.meta.env.VITE_TRACE_URL ?? "http://localhost:18888/traces/detail/";
const TRACE_ID = /^[0-9a-f]{32}$/;

export function TraceLink({ traceId }: { traceId: string | null }) {
  // The ID comes from the stream; only a well-formed one becomes part of a link.
  if (traceId === null || !TRACE_ID.test(traceId)) return null;
  return (
    <a href={`${TRACE_URL}${traceId}`} target="_blank" rel="noreferrer">
      trace
    </a>
  );
}
