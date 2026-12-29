import type { Citation } from "../api/analysis";

export function SourceLink({ projectId, citation }: { projectId: number; citation: Citation }) {
  return (
    <a href={`#/projects/${projectId}/files/${citation.file_id}/${citation.line}`}>
      {citation.path}:{citation.line}
    </a>
  );
}
