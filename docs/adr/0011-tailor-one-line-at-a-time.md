# ADR-0011: The Tailor rewords one line per call, and rewritten lines travel between steps

- **Status:** Accepted
- **Date:** 2026-10-11

## Context

P2-05 asks for a Tailor that returns a `TailoredResume` and a `ChangeLog`, and a Critic from a different
model family that judges each changed line using `get_resume_line`. Five facts shaped the design:

- ADR-0009: only `resume_id` travels between steps; no resume text is written to checkpoints.
- Measured on 11 Oct with `qwen3:4b` (thinking off): given five lines in one call, the model returned all
  five unchanged, three prompts in a row. Given one line per call, it reworded each in 6 to 8 seconds.
- The same probe reworded "Python, Docker, Kubernetes, Azure" for the requirement "Python" as "Python",
  dropping three skills, and turned "Built and maintained REST APIs" into "Designed RESTful web services".
- `phi4-mini`, asked to call `get_resume_line`, sent the tool's schema as its arguments.
- `agent-framework-core` 1.20 cannot connect its MCP tool class to a server on `mcp` 2.3.

## Decision

1. **Rewritten lines travel between steps; original lines still do not.** A `LineChange` holds a line number,
   the new wording and a reason. `TailoredResume` is the stored resume's ID plus a `ChangeLog`; an unchanged
   line is not copied. This is the one exception to ADR-0009: the new wording is model output derived from
   the resume, and the Critic and the user must see it. So checkpoints now hold reworded resume lines.
2. **One model call per line.** `TailorAgent` gets one line with its requirements and answers with a reason
   and a new wording (`TailorOutput`). The model never names a line and never returns a whole resume, so it
   cannot change another line or add one. `ResumeTailor` rewords at most 12 lines a draft: the 12 with
   the closest evidence among those that still need rewording.
3. **Code chooses the lines.** Only lines the Match step named as evidence are reworded, the closest
   evidence first. A line that already contains the requirement word for word is skipped: it has nothing to
   gain, and a list of skills can only lose.
4. **A requirement the resume does not support is never shown to the Tailor.** The model sees a line and the
   requirements that line is evidence for, nothing else.
5. **An answer that changes nothing is no change.** Compared without case and spacing. A change must fit
   one line of at most 500 characters.
6. **Later rounds retry only rejected lines.** Changes the Critic supported are kept as they are; a rejected
   line is sent again with the refused wording and the Critic's reason; a change with no verdict, or one the
   model does not improve, is dropped, so the resume's own line stands.
7. **The Reader and the Tailor share one construction, and the Critic will too** (`StructuredAgent`): no
   tools, a fixed answer shape, one retry, a `chat` span per call, untrusted text inside a tag it cannot
   close.
8. **The Critic will not call the tool itself.** Code fetches the original line through `get_resume_line`
   and the Critic model judges the pair (decided with the developer; built with the Critic).

## Alternatives considered

| Option | Why not |
| --- | --- |
| The Tailor returns the whole rewritten resume | The whole resume in every later checkpoint; the model could add or drop lines |
| All lines in one model call | Measured: `qwen3:4b` copies every line unchanged |
| Store rewritten lines in DocumentDB and pass only an ID | Keeps ADR-0009 whole, but adds a store, a port and clean-up for text the next step needs at once |
| Show the model every requirement of the posting | Invites it to claim the ones the resume does not support |
| Let the model decide which lines to reword | Measured: it rewords a skills list and loses skills |
| The Critic as an agent that calls `get_resume_line` | Measured: `phi4-mini` cannot fill in the arguments, and the framework's MCP class does not connect |

## Consequences

- Good: on the sample resume the Tailor reworded three lines in 26 seconds, kept their numbers and names,
  left the skills list alone and never mentioned the unsupported requirement (`evals/test_tailor.py`).
- Cost: reworded resume lines are now in checkpoints, which are never deleted (ADR-0007). A delete or expiry
  for checkpoints matters more than before.
- Cost: one model call per line: a draft of twelve lines takes about a minute and a half on this CPU.
- Cost: the Tailor inflates verbs ("built" becomes "designed"). The eval keeps this as an expected failure;
  refusing it is the Critic's job.
- Cost: a line is skipped only when it contains the requirement word for word. "PostgreSQL" does not excuse
  "Postgres": such a line is still sent, and the model usually returns it nearly unchanged.
- Cost: lines that are evidence for nothing are never reworded, so a poor match report means a thin draft.
- Cost: the requirement is an instruction by design: the model is told to put its words into the line. A
  requirement such as "CKA certified, 10 years" is thereby invited into the line; only the prompt's "never
  add" rule and the Critic stand against it.
- Reverse: `Tailor` is a protocol; another way of drafting replaces `ResumeTailor` without touching the step.
