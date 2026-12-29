"""Measures the configured AI against the hand-checked samples.

Run in the backend folder: python -m evals.extraction [part of a path ...]
"payroll" was used while the prompt was written. "orders" is the independent test.
"""

import json
import sys
from pathlib import Path

from app.ai.extraction import extract
from app.ai.factory import build_provider
from app.config import PROJECT_ROOT, get_settings
from app.ingestion.source import read_lines

MAX_MISSED = 0.05
MAX_INVENTED = 0.02

type Entry = tuple[int, str, str]


def main(filters: list[str]) -> int:
    settings = get_settings()
    provider = build_provider(settings)
    expected: dict[str, list[list[object]]] = json.loads(
        Path(__file__).with_name("expected.json").read_text(encoding="utf-8")
    )
    print(f"Model: {provider.model}, {settings.llm_chunk_lines} lines per request", flush=True)
    wanted = missed = found = invented = 0
    for path, entries in expected.items():
        if filters and not any(part in path for part in filters):
            continue
        want = {(int(str(line)), str(kind), str(name)) for line, kind, name in entries}
        lines = read_lines(PROJECT_ROOT / "samples" / path)
        result = extract(provider, lines, settings.llm_chunk_lines)
        got: set[Entry] = {(item.line, item.kind, item.name) for item in result.items}
        wanted += len(want)
        missed += len(want - got)
        found += len(got)
        invented += len(got - want)
        print(
            f"\n{path}: {len(want & got)}/{len(want)} found, {len(got - want)} invented, "
            f"{result.rejected_items} rejected, unexplained lines {result.unexplained_lines}, "
            f"{result.failed_chunks} failed parts, "
            f"{result.seconds} s, {result.input_tokens}+{result.output_tokens} tokens"
        )
        for label, items in (("missed", want - got), ("invented", got - want)):
            for line, kind, name in sorted(items):
                print(f"  {label}: line {line} {kind} {name}")
        sys.stdout.flush()

    missed_rate = missed / wanted if wanted else 0.0
    invented_rate = invented / found if found else 0.0
    passed = missed_rate <= MAX_MISSED and invented_rate <= MAX_INVENTED
    print(f"\nMissed {missed}/{wanted} = {missed_rate:.1%} (target at most {MAX_MISSED:.0%})")
    print(f"Invented {invented}/{found} = {invented_rate:.1%} (target at most {MAX_INVENTED:.0%})")
    print("Target reached" if passed else "Target NOT reached")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
