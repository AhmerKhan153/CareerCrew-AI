import { useState, type FormEvent } from "react";

import { isRunId } from "../api";

interface Props {
  onSubmit: (resumeFile: string, jobPosting: string) => Promise<void>;
  onWatch: (runId: string) => void;
}

const SAMPLE_POSTING =
  "Backend Engineer at Contoso. Must have: Python, PostgreSQL database migrations, Terraform. " +
  "Nice to have: coaching and mentoring engineers.";

export function SubmitForm({ onSubmit, onWatch }: Props) {
  const [resumeFile, setResumeFile] = useState("resumes/sample_resume.docx");
  const [jobPosting, setJobPosting] = useState(SAMPLE_POSTING);
  const [existing, setExisting] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent): Promise<void> => {
    event.preventDefault();
    setBusy(true);
    try {
      await onSubmit(resumeFile.trim(), jobPosting.trim());
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="card">
      <form onSubmit={submit}>
        <label>
          Resume file (already in the file store)
          <input value={resumeFile} onChange={(e) => setResumeFile(e.target.value)} required />
        </label>
        <label>
          Job posting
          <textarea
            value={jobPosting}
            onChange={(e) => setJobPosting(e.target.value)}
            rows={4}
            minLength={20}
            required
          />
        </label>
        <button type="submit" disabled={busy}>
          {busy ? "Submitting…" : "Start a run"}
        </button>
      </form>
      <form
        className="watch"
        onSubmit={(event) => {
          event.preventDefault();
          if (isRunId(existing.trim())) onWatch(existing.trim());
        }}
      >
        <label>
          Or watch an existing run
          <input
            value={existing}
            onChange={(e) => setExisting(e.target.value)}
            placeholder="32-character run ID"
            pattern="[0-9a-f]{32}"
          />
        </label>
        <button type="submit" className="secondary">
          Watch
        </button>
      </form>
    </section>
  );
}
