# ADR-0009: A resume is stored as lines with vectors, keyed by its content

- **Status:** Accepted
- **Date:** 2026-10-11

## Context

P2-03 asks for a `DocumentReader` port with a Docling adapter, the profile and per-line embeddings stored with
`pymongo`, and a vector query that finds the right line for a requirement. The Match step and the MCP tools
(P2-04), the Tailor and the Critic (P2-05) all work on single resume lines, so the line is the unit to store.
ADR-0003 chose DocumentDB; this records how it is used. Four facts shaped the design:

- Docling's full install brings PyTorch and layout models (gigabytes) for PDFs. Its light install
  (`docling-slim[format-docx]`) reads Word files with plain parsing code.
- Azure DocumentDB's free tier has the `vector-ivf` index only, not HNSW or DiskANN (ADR-0003).
- Checkpoints are never deleted and hold every message between steps (ADR-0007).
- The database address carries a user and a password, so it is a secret (AGENTS.md §6).

## Decision

1. **One document per line.** `split_lines` turns the resume's Markdown into `ResumeLine`s: one per paragraph,
   list item or table row. Headings are not lines; they become the line's `section`, joined from the outermost
   in. Collection `resume_lines` holds each line with its vector (`_id` is `<resume_id>:<n>`); collection
   `profiles` holds one document per resume: file name, embedding model and line count.
2. **The resume's ID is the SHA-256 of the file's bytes.** The same file is read and embedded once, whoever
   submits it and under whatever name. `profiles` is written last, and `has` asks for the ID together with the
   embedding model: a half-written resume or one embedded by another model is stored again.
3. **Only `resume_id` travels between steps** (amended by ADR-0011: reworded lines travel too). `ResumeProfile` (now `schema_version` 2) no longer carries
   lines, so no resume text is written to checkpoints. Later steps look lines up in the store.
4. **No model reads the resume in the Profile step.** Splitting is plain code; the only model call is the
   embedding of each line's text, through the Worker's one OpenAI-compatible client (`MODEL_EMBEDDING`).
5. **`vector-ivf` with one list, cosine similarity.** One list means a query compares against every vector:
   exact, and a resume has tens of lines. A second, ordinary index on `resume_id` lets the vector query filter
   to one resume. Both are created by `save` (creating them again changes nothing).
6. **DOCX only, with `docling-slim`.** The adapter lives in the Worker and refuses other file names and
   files over 5 MB before parsing. The profiler refuses a resume of more than 400 lines and cuts a line at
   500 characters (a section at 200).
7. **The address is a Dapr secret, read on first use.** The Worker asks its sidecar for `documentdb-uri` when
   the first run needs the store (`LazyResumeStore`), because the sidecar may not be ready at start-up. Errors
   from the driver are reduced to their type: the message can quote the address or a stored line.
8. **The search is proven by a live eval.** `evals/test_profile.py` stores the sample resume in the local
   DocumentDB with the live embedding model and searches it. Unit tests check the commands that are sent.
   The eval runs without a sidecar, so it alone takes the address from `DOCUMENTDB_URI`, exported by hand in
   the shell and never written to a file.

## Alternatives considered

| Option | Why not |
| --- | --- |
| Keep the lines in `ResumeProfile` and pass them from step to step | Simple, but the whole resume would sit in every later checkpoint, and the MCP tools need the store anyway |
| A random ID per upload, or the file name as the ID | Every run would embed the resume again; a name says nothing about the content |
| One vector for the whole resume | The Critic must point at the line a claim comes from |
| Chunks of fixed size with overlap | Built for long prose; a resume is already a list of short claims |
| Full Docling with PDF support | PyTorch and model downloads for a format the sample does not need yet |
| `DOCUMENTDB_URI` as an environment variable of the Worker | A password in the process environment and in `.env`; Dapr's secret store exists for this |
| Run the vector query test in CI | Needs a DocumentDB service container and about 9,000 recorded numbers; the eval covers it locally |

## Consequences

- Good: a resume submitted twice costs one lookup; the workflow carries no resume text; a hijacked model has
  nothing to do with how the resume is split.
- Cost: nothing in CI runs a real vector query. A change to `resume_store.py` needs `make eval` by hand.
- Cost: the vector index fixes the vector length (768) for the whole collection. Moving to a model of another
  length means dropping the collection; see the runbook.
- Cost: `nomic-embed-text` was trained with task prefixes (`search_document:`, `search_query:`). The
  `Embedder` port does not tell the two apart, so texts are embedded without them. Revisit if P2-04's searches
  find the wrong lines.
- Cost: lines are found by their text alone; the `section` is stored and returned but not embedded.
- Cost: stored resumes are never deleted, and anyone holding a file's hash can ask whether it is stored. Fine
  for a local, single-user project; ownership comes with sign-in in Phase 3.
- Cost: PDF resumes fail with `Only DOCX files can be read for now`.
- Reverse: the `ResumeStore`, `DocumentReader` and `Embedder` ports hide all three choices; another database,
  parser or model is a new adapter and a re-embedding of what is stored.
