import { describe, expect, it } from "vitest";

import { parseResult } from "./result";

const change = { n: 4, text: "Coached four junior engineers", reason: "coaching" };
const question = { gap: "Terraform", question: "How have you used Terraform?", listen_for: "IaC" };

function result(interview: unknown, changes: unknown[] = [change]): string {
  return JSON.stringify({ run_id: "abc", resume: { change_log: { changes } }, interview });
}

describe("reading a run's result", () => {
  it("gives the reworded lines and the interview questions", () => {
    expect(parseResult(result({ questions: [question] }))).toEqual({
      changes: [change],
      questions: [question],
    });
  });

  it("tells a Coach that could not be asked from a Coach with nothing to ask", () => {
    expect(parseResult(result(null))?.questions).toBeNull();
    expect(parseResult(result({ questions: [] }))?.questions).toEqual([]);
  });

  it("drops entries that are not what they should be", () => {
    const parsed = parseResult(result({ questions: [question, { gap: 1 }] }, [change, { n: "x" }, null]));

    expect(parsed).toEqual({ changes: [change], questions: [question] });
  });

  it("is null for no result, for text that is not JSON and for another shape", () => {
    expect(parseResult(null)).toBeNull();
    expect(parseResult("")).toBeNull();
    expect(parseResult("<script>alert(1)</script>")).toBeNull();
    expect(parseResult('{"role_title":"Engineer","requirements":[]}')).toBeNull();
  });
});
