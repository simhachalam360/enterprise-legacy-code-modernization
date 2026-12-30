import { useEffect, useState } from "react";

import { messageOf } from "../api/projects";
import { getUnderstanding, type Understanding } from "../api/understanding";

export function ProgramsPage({ projectId }: { projectId: number }) {
  const [data, setData] = useState<Understanding>();
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    getUnderstanding(projectId, controller.signal)
      .then(setData)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId]);

  if (!data) return <p role={error ? "alert" : "status"}>{error || "Loading…"}</p>;

  return (
    <>
      <p>
        <a href={`#/projects/${projectId}`}>Back to project</a>
      </p>
      <h1>Programs and business rules</h1>
      <p>
        AI-generated. Every statement quotes real source lines, but its meaning can still be wrong.
        Open a program to review its rules.
      </p>
      {data.outdated_reviews > 0 && (
        <p>
          {data.outdated_reviews} reviewed rules no longer match the code or the AI model and are
          not shown.
        </p>
      )}
      {data.programs.length === 0 ? (
        <p>No programs yet. Start the AI analysis on the project page.</p>
      ) : (
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Program</th>
                <th>What it does</th>
                <th className="number">To review</th>
                <th className="number">Approved</th>
                <th className="number">Rejected</th>
              </tr>
            </thead>
            <tbody>
              {data.programs.map((program) => (
                <tr key={program.id}>
                  <td>
                    <a href={`#/projects/${projectId}/programs/${program.id}`}>{program.name}</a>
                  </td>
                  <td>{program.summary ?? "Not explained yet"}</td>
                  <td className="number">{program.pending}</td>
                  <td className="number">{program.approved}</td>
                  <td className="number">{program.rejected}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
