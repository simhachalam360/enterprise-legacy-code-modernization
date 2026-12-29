import { PAGE_SIZE } from "../api/projects";

interface Props {
  offset: number;
  total: number;
  onChange: (offset: number) => void;
}

export function Pager({ offset, total, onChange }: Props) {
  if (total <= PAGE_SIZE) return null;
  return (
    <p className="row">
      <button disabled={offset === 0} onClick={() => onChange(offset - PAGE_SIZE)}>
        Previous
      </button>
      <span>
        {offset + 1} to {Math.min(offset + PAGE_SIZE, total)} of {total}
      </span>
      <button disabled={offset + PAGE_SIZE >= total} onClick={() => onChange(offset + PAGE_SIZE)}>
        Next
      </button>
    </p>
  );
}
