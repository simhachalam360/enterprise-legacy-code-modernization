import { useEffect, useState } from "react";

import {
  type FileFilter,
  type Language,
  listFiles,
  messageOf,
  type Page,
  type SourceFile,
} from "../api/projects";
import { Pager } from "./Pager";

const LANGUAGES: Record<Language, string> = {
  cobol: "COBOL",
  copybook: "COBOL copybook",
  jcl: "JCL",
  sql: "SQL",
  bms: "BMS",
};

export function FileTable({ projectId }: { projectId: number }) {
  const [filter, setFilter] = useState<FileFilter | "">("");
  const [offset, setOffset] = useState(0);
  const [files, setFiles] = useState<Page<SourceFile>>();
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    listFiles(projectId, filter, offset, controller.signal)
      .then((page) => {
        setFiles(page);
        setError("");
      })
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId, filter, offset]);

  return (
    <section>
      <h2>Files</h2>
      <label>
        Language{" "}
        <select
          value={filter}
          onChange={(event) => {
            setFilter(event.target.value as FileFilter | "");
            setOffset(0);
          }}
        >
          <option value="">All</option>
          {Object.entries(LANGUAGES).map(([value, label]) => (
            <option key={value} value={value}>
              {label}
            </option>
          ))}
          <option value="other">Other</option>
        </select>
      </label>
      {error && <p role="alert">{error}</p>}
      {files && (
        <>
          <div className="scroll">
            <table>
              <thead>
                <tr>
                  <th>Path</th>
                  <th>Language</th>
                  <th className="number">Lines</th>
                  <th className="number">Bytes</th>
                  <th>SHA-256</th>
                </tr>
              </thead>
              <tbody>
                {files.items.map((file) => (
                  <tr key={file.id}>
                    <td>
                      <a href={`#/projects/${projectId}/files/${file.id}/1`}>{file.path}</a>
                    </td>
                    <td>{file.language ? LANGUAGES[file.language] : "Other"}</td>
                    <td className="number">{file.line_count.toLocaleString()}</td>
                    <td className="number">{file.size_bytes.toLocaleString()}</td>
                    <td>
                      <code title={file.sha256}>{file.sha256.slice(0, 12)}…</code>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager offset={offset} total={files.total} onChange={setOffset} />
        </>
      )}
    </section>
  );
}
