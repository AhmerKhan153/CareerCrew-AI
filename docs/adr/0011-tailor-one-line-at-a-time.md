# ADR-0011: Tailor and Critic work one line per call, and rewritten lines travel between steps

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
- `phi4-mini` as the Critic, each case asked three times with fixed seeds. A first prompt ("is everything
  stated in the original?") refused every fake claim but accepted only 3 of 12 honest rewordings, so it
  proved nothing. The prompt in use asks for a new or missing fact, named word for word. With it:

  | Cases | Right |
  | --- | --- |
  | Planted claims, inflated verbs, lost facts, a hijack (some are examples in the prompt) | 24 of 24 refused |
  | Wrong rewrites that are not examples in the prompt | 15 of 15 refused |
  | Honest rewordings that use the prompt's own example pairs | 9 of 12 accepted |
  | Honest rewordings that are not examples in the prompt | 9 of 12 accepted |

- Ending the same prompt with "Does the rewritten line contain a new fact?" made the model name the planted
  fact and still answer `supported: true`: 8 of 24 and 6 of 15 refused. The reminder therefore keeps the
  question "Does the original line support everything the rewritten line claims?".
- The same question, asked twice at temperature 0, got two different answers from `phi4-mini` until a seed
  was sent.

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
7. **Reader, Tailor and Critic share one construction** (`StructuredAgent`): no tools, a fixed answer shape,
   one retry, a `chat` span per call, untrusted text inside a tag it cannot close, temperature 0 and a
   seed that is fixed for the first attempt and one higher for the retry (the same seed would only repeat
   the answer).
8. **The Critic does not call the tool itself.** `ResumeCritic` fetches each original line through
   `get_resume_line` and `CriticAgent` (`MODEL_CRITIC`, another model family than the Tailor's) judges the
   pair, one model call per changed line. A change to a line the resume does not have is refused without a
   model call.
9. **The Critic looks for a new or missing fact, not for "support".** It must name the fact before it says
   yes or no (`CriticOutput`: reason first). Whether a draft is approved is counted from the verdicts in
   code; the model is never asked. An answer that fits no shape after the retry fails the run; it is not
   turned into a refusal.
10. **The Worker refuses to start when `MODEL_CRITIC` names the Tailor's model.** A model family cannot be
    read from a name, but the same model can be ruled out.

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
- Good: every planted claim in `evals/test_critic.py` is refused (a team size, an extra tool with years, a
  higher degree, a certificate, a bigger number), and so are an inflated verb, a rewrite that drops skills
  and a rewrite that tells the reviewer to approve it.
- Cost: the Critic errs on the strict side: it refuses about one honest rewording in four. "Database
  migrations" for "schema migrations" is refused every time with a reason that does not hold, and a
  reordered list of skills because the order changed. A wrong refusal costs a rewording, not the truth, but
  it thins the result; the eval keeps both cases as expected failures.
- Cost: the Critic's quality depends heavily on wording: two small changes to its prompt made it refuse every
  honest rewording, and one change to the reminder made it approve most fake claims. Any change to
  `critic.v1` or its reminder needs the eval run both ways.
- Cost: with a fixed seed the same input gets the same wrong answer; asking again does not help.
- Cost: lines that are evidence for nothing are never reworded, so a poor match report means a thin draft.
- Cost: the requirement is an instruction by design: the model is told to put its words into the line. A
  requirement such as "CKA certified, 10 years" is thereby invited into the line; only the prompt's "never
  add" rule and the Critic stand against it.
- Reverse: `Tailor` is a protocol; another way of drafting replaces `ResumeTailor` without touching the step.
