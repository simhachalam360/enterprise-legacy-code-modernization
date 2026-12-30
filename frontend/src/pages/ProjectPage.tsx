import { type SubmitEvent, useCallback, useEffect, useState } from "react";

import {
  deleteProject,
  getProject,
  type Job,
  messageOf,
  type ProjectDetail,
  retryJob,
  uploadArchive,
} from "../api/projects";
import { AnalysisPanel } from "../components/AnalysisPanel";
import { FileTable } from "../components/FileTable";

const POLL_MILLISECONDS = 1000;

export function ProjectPage({ projectId }: { projectId: number }) {
  const [project, setProject] = useState<ProjectDetail>();
  const [file, setFile] = useState<File>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Increased to load the project again.
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((value) => value + 1), []);

  const job = project?.latest_job;
  const active = job?.state === "queued" || job?.state === "running";

  useEffect(() => {
    const controller = new AbortController();
    getProject(projectId, controller.signal)
      .then(setProject)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId, version]);

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(reload, POLL_MILLISECONDS);
    return () => clearInterval(timer);
  }, [active, reload]);

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    setError("");
    try {
      await action();
      reload();
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  function upload(event: SubmitEvent) {
    event.preventDefault();
    if (file) void run(() => uploadArchive(projectId, file));
  }

  function remove() {
    if (!window.confirm("Delete this project and all its uploaded files?")) return;
    void run(async () => {
      await deleteProject(projectId);
      window.location.hash = "/projects";
    });
  }

  if (!project) return <p role={error ? "alert" : "status"}>{error || "Loading…"}</p>;

  return (
    <>
      <h1>{project.name}</h1>
      {project.description && <p>{project.description}</p>}
      <form className="row" onSubmit={upload}>
        <label>
          Source code (ZIP){" "}
          <input
            type="file"
            accept=".zip"
            required
            onChange={(event) => setFile(event.target.files?.[0])}
          />
        </label>
        <button disabled={busy || active}>
          {project.file_count > 0 ? "Replace source code" : "Upload"}
        </button>
        <button type="button" disabled={busy || active} onClick={remove}>
          Delete project
        </button>
      </form>
      {error && <p role="alert">{error}</p>}
      {job && (
        <p role="status">
          {describe(job)}{" "}
          {job.state === "failed" && (
            <button disabled={busy} onClick={() => void run(() => retryJob(job.id))}>
              Retry
            </button>
          )}
        </p>
      )}
      {project.file_count > 0 && (
        <>
          <p>
            {project.file_count.toLocaleString()} files, {project.line_count.toLocaleString()} lines
          </p>
          {/* A new key loads the panel and the table again when a job finishes. */}
          <AnalysisPanel
            key={`analysis-${job?.id}-${job?.state}`}
            projectId={projectId}
            localOnly={project.local_only}
            disabled={busy || active}
            run={run}
          />
          <FileTable key={`${job?.id}-${job?.state}`} projectId={projectId} />
        </>
      )}
    </>
  );
}

const JOB_NAMES: Record<Job["type"], string> = {
  inventory: "Reading files",
  analysis: "AI analysis",
  understanding: "AI explanation",
  question: "Answering a question",
};

function describe(job: Job): string {
  const name = JOB_NAMES[job.type];
  switch (job.state) {
    case "queued":
      return "Waiting for the worker to start…";
    case "running":
      return `${name}: ${job.progress}%`;
    case "failed":
      return `${name} failed. ${job.error ?? ""}`;
    case "succeeded":
      return `${name}: complete.`;
  }
}
