import json
from pathlib import Path
from typing import Any

import pytest

from app.ai.extraction import (
    EXAMPLE_ITEMS,
    EXAMPLE_SOURCE,
    Extraction,
    Item,
    extract,
    is_proven,
)
from app.ai.provider import Answer, Message, UnusableAnswerError
from app.config import PROJECT_ROOT
from app.ingestion.source import read_lines

EXPECTED = Path(__file__).parents[1] / "evals" / "expected.json"
SOURCE = """\
       PROGRAM-ID. MAINPGM.
       PROCEDURE DIVISION.
       FIRST-PARA.
           CALL "SUB1" USING WS-A
           PERFORM LAST-PARA.
       LAST-PARA.
           EXIT.""".split("\n")

type Entry = tuple[int, str, str]


class FakeProvider:
    """Answers with the given texts, then with empty lists. Remembers what it was sent."""

    model = "fake"

    def __init__(self, *answers: Any, external: bool = False) -> None:
        self.is_external = external
        self.answers = list(answers)
        self.sent: list[str] = []

    def generate(self, system: str, messages: list[Message], schema: dict[str, Any]) -> Answer:
        self.sent.append(messages[-1].content)
        if "rating" in schema["properties"]:
            return Answer('{"rating":"low","reason":"Short."}', 1, 1, 0.5)
        answer = self.answers.pop(0) if self.answers else []
        if isinstance(answer, Exception):
            raise answer
        if isinstance(answer, str):
            return Answer(answer, 1, 1, 0.5)
        items = [{"line": n, "kind": k, "name": m} for n, k, m in answer]
        return Answer(json.dumps({"items": items}), 1, 1, 0.5)


def found(result: Extraction) -> set[Entry]:
    return {(item.line, item.kind, item.name) for item in result.items}


STRUCTURE = [
    (1, "program", "MAINPGM"),
    (3, "paragraph", "FIRST-PARA"),
    (5, "performs", "LAST-PARA"),
    (6, "paragraph", "LAST-PARA"),
]


def test_correct_answers_are_stored() -> None:
    result = extract(FakeProvider(STRUCTURE, [(4, "calls", "SUB1")]), SOURCE, 60)
    assert found(result) == {*STRUCTURE, (4, "calls", "SUB1")}
    assert (result.rejected_items, result.unexplained_lines, result.failed_chunks) == (0, [], 0)
    assert result.complexity is not None and result.complexity.rating == "low"
    assert (result.input_tokens, result.cost_usd) == (3, 1.5)


def test_invented_items_are_dropped_and_wrong_lines_corrected() -> None:
    wrong = [
        (5, "calls", '"sub1"'),
        (4, "calls", "WS-A"),
        (900, "reads", "GHOST"),
        (0, "calls", ""),
    ]
    result = extract(FakeProvider(STRUCTURE, wrong), SOURCE, 60)
    assert found(result) == {*STRUCTURE, (4, "calls", "SUB1")}
    assert result.rejected_items == 3


def test_overlooked_lines_get_a_second_chance() -> None:
    provider = FakeProvider(STRUCTURE, [], [(4, "calls", "SUB1")])
    result = extract(provider, SOURCE, 60)
    assert (4, "calls", "SUB1") in found(result)
    assert provider.sent[2].startswith('4:            CALL "SUB1" USING WS-A\n')

    # Still overlooked together, but found when asked alone.
    result = extract(FakeProvider(STRUCTURE, [], [], [(4, "calls", "SUB1")]), SOURCE, 60)
    assert (4, "calls", "SUB1") in found(result)

    result = extract(FakeProvider(STRUCTURE), SOURCE, 60)
    assert result.unexplained_lines == [4]

    result = extract(FakeProvider(), SOURCE, 60)
    assert result.unexplained_lines == [1, 3, 4, 5, 6]


@pytest.mark.parametrize("bad", ["not json", '{"items":[{"line":1}]}', UnusableAnswerError("x")])
def test_one_unusable_part_does_not_stop_the_file(bad: Any) -> None:
    lines = SOURCE + [""] * 20 + ["           CALL 'SUB2'."]
    provider = FakeProvider(bad, [], [(28, "calls", "SUB2")])
    result = extract(provider, lines, 20)
    assert result.failed_chunks == 1
    assert found(result) == {(28, "calls", "SUB2")}


def test_secrets_are_hidden_only_from_external_services() -> None:
    lines = [*SOURCE, '           MOVE "hunter2" TO WS-PASSWORD.']
    external = FakeProvider(external=True)
    extract(external, lines, 60)
    assert "hunter2" not in "".join(external.sent)
    local = FakeProvider()
    extract(local, lines, 60)
    assert "hunter2" in "".join(local.sent)


def test_hand_checked_lists_pass_the_citation_check() -> None:
    entries = [(EXAMPLE_SOURCE.split("\n"), entry) for entry in EXAMPLE_ITEMS]
    for path, items in json.loads(EXPECTED.read_text(encoding="utf-8")).items():
        lines = read_lines(PROJECT_ROOT / "samples" / path)
        entries += [(lines, tuple(item)) for item in items]
    assert len(entries) == 71 + len(EXAMPLE_ITEMS)
    for lines, (line, kind, name) in entries:
        assert is_proven(Item.model_validate({"line": line, "kind": kind, "name": name}), lines), (
            name,
            line,
        )


@pytest.mark.parametrize(
    ("line", "kind", "name"),
    [
        ('           CALL "SUB1" USING WS-A', "calls", "WS-A"),
        ('      * CALL "OLD" was removed', "calls", "OLD"),
        ("           PERFORM UNTIL WS-DONE", "performs", "UNTIL"),
        ("           PERFORM WS-COUNT TIMES", "performs", "WS-COUNT"),
        ("           PERFORM READ-ALL-NOW", "performs", "READ-ALL"),
        ("           MOVE 0 TO LK-TAX", "writes", "LK-TAX"),
        ("           SUBTRACT A FROM B", "reads", "B"),
        ("           END-READ.", "paragraph", "END-READ"),
        ("           EXIT.", "paragraph", "EXIT"),
        ("               DELETE FROM ORDERS", "reads", "ORDERS"),
        ("           END-READ", "reads", "END-READ"),
    ],
)
def test_wrong_items_are_not_proven(line: str, kind: str, name: str) -> None:
    lines = ["       PROCEDURE DIVISION.", line]
    if "DELETE" in line:
        lines.insert(1, "           EXEC SQL")
    item = Item.model_validate({"line": len(lines), "kind": kind, "name": name})
    assert not is_proven(item, lines)


def test_data_division_names_are_not_paragraphs() -> None:
    lines = ["       LINKAGE SECTION.", "       PROCEDURE DIVISION.", "       1000-EXIT."]
    assert not is_proven(Item(line=1, kind="paragraph", name="LINKAGE"), lines)
    assert is_proven(Item(line=3, kind="paragraph", name="1000-EXIT"), lines)
