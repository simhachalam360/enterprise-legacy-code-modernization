import { type SubmitEvent, useCallback, useEffect, useState } from "react";

import { messageOf, retryJob } from "../api/projects";
import {
  askQuestion,
  getUnderstanding,
  listQuestions,
  type Question,
} from "../api/understanding";
import { Citations } from "../components/Citations";

const POLL_MILLISECONDS = 1000;

export function QuestionsPage({ projectId }: { projectId: number }) {
  const [questions, setQuestions] = useState<Question[]>();
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [programs, setPrograms] = useState<string[]>([]);
  // Increased to load the questions again.
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((value) => value + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    listQuestions(projectId, controller.signal)
      .then((page) => setQuestions(page.items))
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId, version]);

  useEffect(() => {
    const controller = new AbortController();
    getUnderstanding(projectId, controller.signal)
      .then((data) => setPrograms(data.programs.map(({ name }) => name)))
      .catch(() => {}); // only a hint, so the page also works without it
    return () => controller.abort();
  }, [projectId]);

  const waiting = questions?.some(
    ({ job }) => job.state === "queued" || job.state === "running",
  );
  useEffect(() => {
    if (!waiting) return;
    const timer = setInterval(reload, POLL_MILLISECONDS);
    return () => clearInterval(timer);
  }, [waiting, reload]);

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

  function ask(event: SubmitEvent) {
    event.preventDefault();
    void run(async () => {
      await askQuestion(projectId, text);
      setText("");
    });
  }

  return (
    <>
      <p>
        <a href={`#/projects/${projectId}`}>Back to project</a>
      </p>
      <h1>Questions about the code</h1>
      <p>
        AI-generated answers. Each one cites source lines; check them before you rely on the answer.
      </p>
      {programs.length > 0 && (
        <p>Answers come only from the programs in this project: {programs.join(", ")}.</p>
      )}
      <form className="row" onSubmit={ask}>
        <label className="grow">
          Question{" "}
          <input
            value={text}
            required
            minLength={3}
            maxLength={500}
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <button disabled={busy || waiting}>Ask</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {!questions && !error && <p role="status">Loading…</p>}
      {questions?.map((question) => (
        <section key={question.id} className="rule">
          <h2>{question.text}</h2>
          <p role={question.status === "pending" ? "status" : undefined}>{describe(question)}</p>
          <Citations projectId={projectId} items={question.citations} />
          {question.job.state === "failed" && (
            <button disabled={busy} onClick={() => void run(() => retryJob(question.job.id))}>
              Retry
            </button>
          )}
        </section>
      ))}
    </>
  );
}

function describe({ status, answer, outdated, job }: Question): string {
  if (job.state === "failed") return `No answer. ${job.error ?? ""}`;
  switch (status) {
    case "pending":
      return "Looking for the answer…";
    case "not_found":
      return "The AI did not find the answer in the code of this project.";
    case "unproven":
      return "The AI gave an answer that no source line proves, so it is not shown.";
    case "answered":
      return outdated
        ? `${answer} (The code has changed since. Ask again to be sure.)`
        : (answer ?? "");
  }
}
