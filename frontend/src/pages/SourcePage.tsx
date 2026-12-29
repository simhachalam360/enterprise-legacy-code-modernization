import { useEffect, useRef, useState } from "react";

import { getSource, type SourceLines } from "../api/analysis";
import { messageOf } from "../api/projects";

const WINDOW = 500;

interface Props {
  projectId: number;
  fileId: number;
  line: number;
}

export function SourcePage({ projectId, fileId, line }: Props) {
  const [start, setStart] = useState(Math.max(1, line - WINDOW / 2));
  const [source, setSource] = useState<SourceLines>();
  const [error, setError] = useState("");
  const marked = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const controller = new AbortController();
    getSource(projectId, fileId, start, WINDOW, controller.signal)
      .then(setSource)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId, fileId, start]);

  useEffect(() => {
    marked.current?.scrollIntoView?.({ block: "center" });
  }, [source]);

  if (!source) return <p role={error ? "alert" : "status"}>{error || "Loading…"}</p>;
  const last = source.start + source.lines.length - 1;

  return (
    <>
      <p>
        <a href={`#/projects/${projectId}`}>Back to project</a>
      </p>
      <h1>{source.path}</h1>
      {error && <p role="alert">{error}</p>}
      {source.total > WINDOW && (
        <p className="row">
          <button disabled={start === 1} onClick={() => setStart(Math.max(1, start - WINDOW))}>
            Previous
          </button>
          <span>
            Lines {source.start} to {last} of {source.total}
          </span>
          <button disabled={last >= source.total} onClick={() => setStart(start + WINDOW)}>
            Next
          </button>
        </p>
      )}
      <pre className="source">
        {source.lines.map((text, index) => {
          const number = source.start + index;
          const isMarked = number === line;
          return (
            <span key={number} ref={isMarked ? marked : null} className={isMarked ? "marked" : ""}>
              <span className="line-number">{number}</span>
              {text}
              {"\n"}
            </span>
          );
        })}
      </pre>
    </>
  );
}
