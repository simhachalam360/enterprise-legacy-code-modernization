import type { Citation } from "../api/analysis";
import { SourceLink } from "./SourceLink";

export function Citations({ projectId, items }: { projectId: number; items: Citation[] }) {
  return (
    <span className="citations">
      {items.map((citation) => (
        <span key={`${citation.file_id}:${citation.line}`} className="citation">
          <SourceLink projectId={projectId} citation={citation} />
        </span>
      ))}
    </span>
  );
}
