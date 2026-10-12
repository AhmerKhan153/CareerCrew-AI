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
}

/** Read the result out of the run's state; null when there is none or it has another shape. */
export function parseResult(result: string | null | undefined): RunResult | null {
  if (!result) return null;
  try {
    const value = JSON.parse(result) as {
      resume?: { change_log?: { changes?: unknown } };
      interview?: { questions?: unknown } | null;
    };
    const changes = value.resume?.change_log?.changes;
    if (!Array.isArray(changes)) return null;
    const questions = value.interview?.questions;
    return {
      changes: changes.filter(isChange),
      questions: Array.isArray(questions) ? questions.filter(isQuestion) : null,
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
