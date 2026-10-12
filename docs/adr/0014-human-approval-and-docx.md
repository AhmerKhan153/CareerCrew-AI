# ADR-0014: A run waits for its owner in a checkpoint, and the DOCX is the original with lines replaced

- **Status:** Accepted
- **Date:** 2026-10-12

## Context

P2-08 asks that the workflow pauses after the Critic and resumes on the owner's decision, that the approved
result is saved as DOCX through the Dapr `files` binding, and that rejecting a line removes it from the DOCX.
Five facts shaped the design:

- Agent Framework has its own pause: a step calls `request_info`, the workflow stops, and the question is
  kept in the checkpoint as a pending request until `run(responses=...)` answers it. Tried in isolation
  first: a new workflow object resumed from the checkpoint with the answer.
- Our checkpoint storage (ADR-0007) writes plain JSON and refused checkpoints with pending requests.
- A person cannot judge a rewording without the line it replaces. ADR-0009 kept resume text out of
  messages; ADR-0011 let reworded lines travel.
- The resume was read by a parser; the file itself is in the file store.
- A decision can arrive minutes or days later, at a Worker that was restarted in between.

## Decision

1. **The Approve step asks with `request_info` and the workflow stops.** `run_tailoring` then returns the
   `ApprovalRequest` instead of a result; `resume_tailoring` goes on from the checkpoint with an
   `ApprovalDecision`. Nothing runs while a run waits, and any Worker can go on with it.
2. **The checkpoint storage stores pending requests as JSON**: the question as a contract and the *name* of
   the contract the answer must be. Both must be registered; nothing is pickled.
3. **A waiting run has the status `waiting_for_approval`, and its question is the state's `result`.**
   `RunState` keeps its shape. A waiting run that is delivered again is left alone.
4. **The decision is `POST /runs/{run_id}/decision` with the rejected lines.** Every other proposed change
   is accepted. The API checks that the run waits and that each rejected line was proposed, marks the run
   running, and publishes the decision on its own topic (`decisions`); the Worker subscribes to both.
   A second decision gets 409; one that cannot be queued puts the run back to waiting. Two decisions sent
   at the same moment can both be queued, because run state has no concurrency check: the workflow may then
   run its last steps twice and the file reflects whichever decision was written last.
5. **The approver sees the original line next to the new one.** The Critic already reads each original
   through `get_resume_line`; it now keeps it in its verdict (`LineVerdict.original`, `CriticVerdict`
   version 3), so the question and the file need no second lookup. This widens the exception of ADR-0011:
   the original text of *changed* lines now travels between steps and sits in checkpoints and, while a run
   waits, in its state.
6. **A new Export step writes the file.** `ResumeExporter` reads the original file, a `ResumeWriter`
   (python-docx in the Worker) replaces each accepted line in it, and the copy is stored as
   `tailored/<run_id>.docx` through `FileStore.write`. Layout, styles and unchanged lines stay.
7. **A line is found in the file by its text**, compared without regard to spacing, in the body and in
   table cells. One that is not found is left as it is and reported (`lines_not_in_file`), never guessed at.
8. **Rejecting a line means its change is not applied**: the file keeps the resume's own wording.
   Rejecting everything, or having nothing to approve, writes no file. A run with no supported change
   does not stop to ask.
9. **The run's result (`RunResult` version 2) names the file.** The Coach still comes last.
10. **A live watcher is told with a custom AG-UI event**, `approval_requested`; the stream stays open.
    `RunEvent` gained that event type and stays at `schema_version` 1: the change only adds a value, and
    the Worker and the API are released together.
11. **The writer leaves alone what it cannot replace cleanly**: a paragraph with a link or a field in it,
    and a wording with nothing printable in it. Both are reported like a line that was not found. All lines
    are located in the untouched file before any is written.

## Alternatives considered

| Option | Why not |
| --- | --- |
| End the run at the Critic and start a second run for the file | No pause to learn from; two runs to keep together |
| Fetch the originals again in the Approve and Export steps | Two more collaborators and tool calls for text the Critic just read |
| Build a new DOCX from the stored lines | Loses the owner's layout, which is most of what a resume is |
| Find lines in the file by position | The parser's line numbers do not map to the file's paragraphs |
| Let the owner edit a line before accepting (the blueprint's "accept or edit") | An edited line is a new claim nobody checked; it would have to go back to the Critic |
| A new field on `RunState` for the question | A contract change for every reader; the result field is free while a run waits |
| Download the file through the API | Needs sign-in to be safe; the file is in the store until then |

## Consequences

- Good: seen live on 12 Oct: a run stopped with two proposed changes; a decision rejecting one resumed it;
  the DOCX had the accepted wording and kept the rejected line's original; the page showed both.
- Good: a waiting run costs nothing and survives restarts; the test replays it through JSON.
- Cost: a run can wait forever. There is no timeout and no way to cancel.
- Cost: original text of changed lines is now in checkpoints and run state, which are never deleted.
- Cost: a decision published before the Worker ever subscribed to `decisions` is dropped by RabbitMQ; the
  run then shows `running` and nothing moves.
- Cost: a line the writer cannot find is silently unchanged in the file unless the result is read. That
  includes lines with a link in them (an email address, a profile), lines longer than 500 characters,
  headers, text boxes and nested tables; and of two identical lines the first one is taken.
- Cost: a decision for a run whose checkpoint is from an older version of the workflow fails the run
  ("can no longer be continued"): runs that wait across a deployment are lost.
- Cost: the whole file is read into memory and sent to the sidecar as Base64 (resumes are small).
- Cost: old checkpoints cannot be resumed (two contracts changed and a step was added).
- Reverse: `Exporter`, `ResumeWriter` and `FileStore` are ports; another format or store is a new adapter.
