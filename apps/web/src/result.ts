// The result of a finished run, as the API returns it in `result` (a `RunResult` as JSON).
// Everything in it is model output: the page shows it as text and never as HTML.

export interface LineChange {
  n: number;
  text: string;
  reason: string;
}

export interface InterviewQuestion {
  gap: string;
  question: string;
  listen_for?: string;
}

export interface RunResult {
  changes: LineChange[];
  questions: InterviewQuestion[] | null;
  docxFile: string | null;
  linesNotInFile: number[];
}

// One change the run asks its owner about: the resume's own line and the proposed wording.
export interface ProposedChange {
  n: number;
  original: string;
  text: string;
  reason: string;
}

/** Read the result out of the run's state; null when there is none or it has another shape. */
export function parseResult(result: string | null | undefined): RunResult | null {
  if (!result) return null;
  try {
    const value = JSON.parse(result) as {
      resume?: { change_log?: { changes?: unknown } };
      interview?: { questions?: unknown } | null;
      docx_file?: unknown;
      lines_not_in_file?: unknown;
    };
    const changes = value.resume?.change_log?.changes;
    if (!Array.isArray(changes)) return null;
    const questions = value.interview?.questions;
    return {
      changes: changes.filter(isChange),
      questions: Array.isArray(questions) ? questions.filter(isQuestion) : null,
      docxFile: typeof value.docx_file === "string" ? value.docx_file : null,
      linesNotInFile: Array.isArray(value.lines_not_in_file)
        ? value.lines_not_in_file.filter((n): n is number => typeof n === "number")
        : [],
    };
  } catch {
    return null;
  }
}

function isChange(value: unknown): value is LineChange {
  const change = value as LineChange;
  return typeof change?.n === "number" && typeof change.text === "string" && typeof change.reason === "string";
}

function isQuestion(value: unknown): value is InterviewQuestion {
  const question = value as InterviewQuestion;
  return typeof question?.gap === "string" && typeof question.question === "string";
}

/**
 * Read what a waiting run asks (an `ApprovalRequest` as JSON in the state's `result`);
 * null when it is something else.
 */
export function parseApproval(result: string | null | undefined): ProposedChange[] | null {
  if (!result) return null;
  try {
    const value = JSON.parse(result) as { changes?: unknown };
    if (!Array.isArray(value.changes)) return null;
    const changes = value.changes.filter(isProposed);
    return changes.length > 0 ? changes : null;
  } catch {
    return null;
  }
}

function isProposed(value: unknown): value is ProposedChange {
  const change = value as ProposedChange;
  return isChange(value) && typeof change.original === "string";
}
