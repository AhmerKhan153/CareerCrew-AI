import { describe, expect, it } from "vitest";

import { parseApproval, parseResult } from "./result";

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
      docxFile: null,
      linesNotInFile: [],
    });
  });

  it("tells a Coach that could not be asked from a Coach with nothing to ask", () => {
    expect(parseResult(result(null))?.questions).toBeNull();
    expect(parseResult(result({ questions: [] }))?.questions).toEqual([]);
  });

  it("drops entries that are not what they should be", () => {
    const parsed = parseResult(result({ questions: [question, { gap: 1 }] }, [change, { n: "x" }, null]));

    expect(parsed).toMatchObject({ changes: [change], questions: [question] });
  });

  it("is null for no result, for text that is not JSON and for another shape", () => {
    expect(parseResult(null)).toBeNull();
    expect(parseResult("")).toBeNull();
    expect(parseResult("<script>alert(1)</script>")).toBeNull();
    expect(parseResult('{"role_title":"Engineer","requirements":[]}')).toBeNull();
  });
});

describe("reading the file of a result", () => {
  it("gives the file's name and the lines that were not found in it", () => {
    const parsed = parseResult(
      JSON.stringify({
        resume: { change_log: { changes: [change] } },
        interview: null,
        docx_file: "tailored/abc.docx",
        lines_not_in_file: [4, "x"],
      }),
    );

    expect([parsed?.docxFile, parsed?.linesNotInFile]).toEqual(["tailored/abc.docx", [4]]);
  });
});

describe("reading what a waiting run asks", () => {
  const proposed = { n: 4, original: "Mentored engineers", text: "Coached engineers", reason: "r" };

  it("gives each proposed change with its original", () => {
    expect(parseApproval(JSON.stringify({ run_id: "abc", changes: [proposed] }))).toEqual([proposed]);
  });

  it("is null for a result, for nothing and for changes without an original", () => {
    expect(parseApproval(result(null))).toBeNull();
    expect(parseApproval(null)).toBeNull();
    expect(parseApproval("not json")).toBeNull();
    expect(parseApproval(JSON.stringify({ changes: [change] }))).toBeNull();
  });
});
