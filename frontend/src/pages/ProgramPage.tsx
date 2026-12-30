import { useEffect, useState } from "react";

import { messageOf } from "../api/projects";
import {
  getProgram,
  type ProgramDetail,
  reviewRule,
  type ReviewStatus,
  type Rule,
} from "../api/understanding";
import { Citations } from "../components/Citations";
import { SourceLink } from "../components/SourceLink";

const LABELS: Record<ReviewStatus, string> = {
  pending: "To review",
  approved: "Approved",
  rejected: "Rejected",
};

interface Props {
  projectId: number;
  programId: number;
}

export function ProgramPage({ projectId, programId }: Props) {
  const [program, setProgram] = useState<ProgramDetail>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    getProgram(projectId, programId, controller.signal)
      .then(setProgram)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId, programId]);

  if (!program) return <p role={error ? "alert" : "status"}>{error || "Loading…"}</p>;

  async function review(rule: Rule, status: ReviewStatus) {
    setBusy(true);
    setError("");
    try {
      const saved = await reviewRule(projectId, rule.id, status);
      setProgram(
        (current) =>
          current && {
            ...current,
            rules: current.rules.map((item) => (item.id === saved.id ? saved : item)),
          },
      );
    } catch (reason) {
      setError(messageOf(reason));
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <p>
        <a href={`#/projects/${projectId}/programs`}>Back to programs</a>
      </p>
      <h1>{program.name}</h1>
      <p>
        <SourceLink projectId={projectId} citation={program.citation} />
      </p>
      <p>{program.summary ?? "Not explained yet. Start the explanation on the project page."}</p>
      {error && <p role="alert">{error}</p>}
      <h2>Business rules</h2>
      <p>
        AI-generated. Compare each rule with its source lines, then approve or reject it.
      </p>
      {program.rules.length === 0 && <p>No business rules found.</p>}
      <ul className="rules">
        {program.rules.map((rule) => (
          <li key={rule.id} className={`rule rule-${rule.status}`}>
            <p>{rule.text}</p>
            <Citations projectId={projectId} items={rule.citations} />
            <p className="row">
              <strong>{LABELS[rule.status]}</strong>
              {rule.status !== "approved" && (
                <button disabled={busy} onClick={() => void review(rule, "approved")}>
                  Approve
                </button>
              )}
              {rule.status !== "rejected" && (
                <button disabled={busy} onClick={() => void review(rule, "rejected")}>
                  Reject
                </button>
              )}
              {rule.status !== "pending" && (
                <button disabled={busy} onClick={() => void review(rule, "pending")}>
                  Undo
                </button>
              )}
            </p>
          </li>
        ))}
      </ul>
      <h2>Step by step</h2>
      <ol>
        {program.steps.map((step, index) => (
          <li key={index}>
            {step.text} <Citations projectId={projectId} items={step.citations} />
          </li>
        ))}
      </ol>
    </>
  );
}
