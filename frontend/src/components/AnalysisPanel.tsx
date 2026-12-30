import { useEffect, useState } from "react";

import { type AnalysisSummary, getAnalysis, startAnalysis } from "../api/analysis";
import { messageOf, setLocalOnly } from "../api/projects";
import { startUnderstanding } from "../api/understanding";
import { SourceLink } from "./SourceLink";

interface Props {
  projectId: number;
  localOnly: boolean;
  disabled: boolean;
  run: (action: () => Promise<unknown>) => Promise<void>;
}

export function AnalysisPanel({ projectId, localOnly, disabled, run }: Props) {
  const [summary, setSummary] = useState<AnalysisSummary>();
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    getAnalysis(projectId, controller.signal)
      .then(setSummary)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId]);

  if (!summary) return error ? <p role="alert">{error}</p> : null;
  const misses = summary.possible_misses;

  return (
    <section>
      <h2>AI analysis</h2>
      <p>
        Model: {summary.model} ({summary.external ? "external service" : "on this computer"}).{" "}
        {summary.analyzed_files} of {summary.cobol_files} COBOL files analyzed.
      </p>
      <label>
        <input
          type="checkbox"
          checked={localOnly}
          disabled={disabled}
          onChange={(event) => {
            const value = event.target.checked;
            const question =
              "Allow this project's source code to be sent to an external AI service?";
            if (value || window.confirm(question)) void run(() => setLocalOnly(projectId, value));
          }}
        />{" "}
        Local only: never send this code to an external AI service
      </label>
      <p className="row">
        <button disabled={disabled} onClick={() => void run(() => startAnalysis(projectId))}>
          {summary.analyzed_files > 0 ? "Analyze again" : "Analyze with AI"}
        </button>
        {summary.analyzed_files > 0 && (
          <>
            <button
              disabled={disabled}
              onClick={() => void run(() => startUnderstanding(projectId))}
            >
              Explain programs and find rules
            </button>
            <a href={`#/projects/${projectId}/graph`}>Dependency graph</a>
            <a href={`#/projects/${projectId}/programs`}>Programs and rules</a>
            <a href={`#/projects/${projectId}/questions`}>Ask a question</a>
          </>
        )}
      </p>
      {summary.analyzed_files > 0 && (
        <p>
          {summary.rejected_items} AI answers did not match the source and were dropped.{" "}
          {summary.failed_chunks > 0 &&
            `${summary.failed_chunks} parts got no usable answer; analyze again to retry them. `}
          AI time {Math.round(summary.seconds)} s,{" "}
          {(summary.input_tokens + summary.output_tokens).toLocaleString()} tokens
          {summary.cost_usd ? `, about $${summary.cost_usd.toFixed(2)}` : ""}.
        </p>
      )}
      {misses.length > 0 && (
        <details>
          <summary>{misses.length} lines may have been missed. Check them yourself.</summary>
          <ul>
            {misses.map((citation) => (
              <li key={`${citation.file_id}:${citation.line}`}>
                <SourceLink projectId={projectId} citation={citation} />
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
