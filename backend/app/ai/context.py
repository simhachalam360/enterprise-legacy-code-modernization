"""Chooses the source lines the AI gets to see, using the dependency graph."""

import math
import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from itertools import pairwise

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.extraction import MAX_LINE_LENGTH, is_comment
from app.ai.provider import AIProvider
from app.ai.redaction import redact
from app.errors import NotFoundError
from app.ingestion.languages import COBOL_LANGUAGES
from app.ingestion.source import read_lines
from app.ingestion.storage import Storage
from app.models import BusinessRule, Edge, Finding, Project, SourceFile, Symbol

MAX_BLOCK_LINES = 60
MAX_NOTES = 12
_NEIGHBOUR_WEIGHT = 0.4
_NOTE_WEIGHT = 0.7  # AI text helps to find code, but the code itself counts more

_PROCEDURE_DIVISION = re.compile(r"\bPROCEDURE\s+DIVISION\b", re.IGNORECASE)
_ALWAYS_USEFUL = re.compile(r"\bPROGRAM-ID\b|^\s*SELECT\b", re.IGNORECASE)
_DEFINITION = re.compile(r"^(?:.{6} )?\s*(?P<level>\d\d?)\s+(?P<name>[A-Z][\w-]*)", re.IGNORECASE)
_NAME = re.compile(r"[A-Z0-9][\w-]*", re.IGNORECASE)
_STOP_WORDS = frozenset(
    "the and for are was were what which who whom how when where why does did has have had with "
    "from that this these those into any all can could should would will many much long there "
    "than then its their they them program code system get gets used use".split()
)


@dataclass(frozen=True, eq=False)
class CodeFile:
    path: str
    sha256: str
    lines: list[str]
    shown: list[str]  # shortened, and without secrets when the AI service is external


@dataclass(frozen=True, eq=False)
class Line:
    file: CodeFile
    number: int

    @property
    def original(self) -> str:
        return self.file.lines[self.number - 1]

    @property
    def shown(self) -> str:
        text = self.file.shown[self.number - 1].rstrip()
        return text[7:] if text[:7].isspace() else text


@dataclass(frozen=True)
class Context:
    """Numbered text for the AI. Number n in the text is `lines[n - 1]`."""

    text: str
    lines: list[Line]
    notes: str = ""  # earlier AI statements about these lines


@dataclass(frozen=True)
class Note:
    """A checked AI statement, and the places (path and line) that prove it."""

    text: str
    places: frozenset[tuple[str, int]]


@dataclass(eq=False)
class Block:
    """A paragraph, or another piece of a file between two symbols."""

    file: CodeFile
    start: int
    end: int

    def lines(self) -> list[Line]:
        return [Line(self.file, number) for number in range(self.start, self.end + 1)]


@dataclass(eq=False)
class Program:
    symbol: Symbol
    file: CodeFile
    copybooks: list[CodeFile]
    uses: list[str]
    used_by: list[str]


@dataclass
class Codebase:
    programs: list[Program] = field(default_factory=list)
    blocks: list[Block] = field(default_factory=list)
    neighbours: dict[int, set[int]] = field(default_factory=dict)  # positions in `blocks`
    notes: list[Note] = field(default_factory=list)


def load_codebase(
    session: Session, storage: Storage, project: Project, provider: AIProvider
) -> Codebase:
    files: dict[int, CodeFile] = {}
    for row in session.scalars(
        select(SourceFile)
        .where(SourceFile.project_id == project.id, SourceFile.language.in_(COBOL_LANGUAGES))
        .order_by(SourceFile.path)
    ):
        try:
            lines = read_lines(storage.source_file(project.id, project.source_dir or "", row.path))
        except FileNotFoundError as error:
            raise NotFoundError(
                "The stored source code is missing. Upload the source code again."
            ) from error
        visible = redact(lines) if provider.is_external else lines
        shown = [line[:MAX_LINE_LENGTH] for line in visible]
        files[row.id] = CodeFile(row.path, row.sha256, lines, shown)

    symbols = list(
        session.scalars(
            select(Symbol)
            .where(Symbol.source_file_id.in_(files))
            .order_by(Symbol.source_file_id, Symbol.start_line, Symbol.id)
        )
    )
    by_id = {symbol.id: symbol for symbol in symbols}
    edges = list(
        session.scalars(select(Edge).where(Edge.source_symbol_id.in_(by_id)).order_by(Edge.id))
    )
    codebase = Codebase(blocks=_blocks(files, symbols))
    _link(codebase, files, by_id, edges)
    codebase.notes = _load_notes(session, project.id, provider)

    programs: dict[int, list[Symbol]] = defaultdict(list)
    for symbol in symbols:
        if symbol.kind == "program":
            programs[symbol.source_file_id].append(symbol)

    def owner(edge: Edge) -> Symbol | None:
        """The program, not the paragraph, that contains the reference."""
        candidates = programs[by_id[edge.source_symbol_id].source_file_id]
        return next((p for p in candidates if p.start_line <= edge.line <= p.end_line), None)

    owned: dict[int, list[Edge]] = defaultdict(list)
    used_by: dict[int, set[str]] = defaultdict(set)
    for edge in edges:
        program = owner(edge)
        if program is None:
            continue
        owned[program.id].append(edge)
        if edge.kind == "calls" and edge.target_symbol_id is not None:
            used_by[edge.target_symbol_id].add(program.name)
    includes: dict[int, list[int]] = defaultdict(list)  # copybook symbols by file
    for edge in edges:
        if edge.kind == "includes" and edge.target_symbol_id in by_id:
            includes[by_id[edge.source_symbol_id].source_file_id].append(edge.target_symbol_id)

    for symbol in symbols:
        if symbol.kind != "program":
            continue
        direct = [
            edge.target_symbol_id
            for edge in owned[symbol.id]
            if edge.kind == "includes" and edge.target_symbol_id in by_id
        ]
        codebase.programs.append(
            Program(
                symbol=symbol,
                file=files[symbol.source_file_id],
                copybooks=[files[file_id] for file_id in _included_files(direct, includes, by_id)],
                uses=sorted({e.target_name for e in owned[symbol.id] if e.kind == "calls"}),
                used_by=sorted(used_by[symbol.id]),
            )
        )
    codebase.programs.sort(key=lambda program: (program.file.path, program.symbol.start_line))
    return codebase


def program_contexts(program: Program, part_lines: int, max_chars: int) -> list[Context]:
    """The program's statements in parts, each with the data definitions it uses."""
    file, symbol = program.file, program.symbol
    lines = [Line(file, n) for n in range(symbol.start_line, symbol.end_line + 1)]
    procedure = next(
        (
            index
            for index, line in enumerate(lines)
            if _PROCEDURE_DIVISION.search(line.original) and not is_comment(line.original)
        ),
        0,
    )
    header, body = lines[:procedure], lines[procedure:]
    contexts = []
    for part in _parts(body, part_lines, max_chars):
        support = _definitions(part, header, program.copybooks)
        room = max_chars - _size(part)
        kept = []
        for line in support:
            room -= len(line.shown) + 6
            if room < 0:
                break
            kept.append(line)
        contexts.append(render([*kept, *part]))
    return contexts


def question_context(codebase: Codebase, question: str, max_chars: int) -> Context:
    """Everything when it fits, otherwise the blocks that match the question best."""
    blocks = codebase.blocks
    chosen = set(range(len(blocks)))
    if sum(_size(block.lines()) for block in blocks) > max_chars:
        chosen = set()
        room = max_chars
        for position in _ranked(codebase, question):
            size = _size(blocks[position].lines())
            if size <= room:
                chosen.add(position)
                room -= size
    context = render([line for position in sorted(chosen) for line in blocks[position].lines()])
    return Context(context.text, context.lines, _related_notes(codebase, question, context.lines))


def render(lines: list[Line]) -> Context:
    parts = []
    previous: Line | None = None
    for number, line in enumerate(lines, 1):
        if previous is None or previous.file is not line.file:
            parts.append(f"=== {line.file.path}")
        elif line.number != previous.number + 1:
            parts.append("...")
        parts.append(f"{number}: {line.shown}")
        previous = line
    return Context("\n".join(parts), lines)


def _size(lines: Iterable[Line]) -> int:
    return sum(len(line.shown) + 6 for line in lines)


def _parts(lines: list[Line], part_lines: int, max_chars: int) -> Iterator[list[Line]]:
    """Cut at paragraph names where possible."""
    while lines:
        end = 0
        room = max_chars
        while end < min(len(lines), part_lines):
            room -= len(lines[end].shown) + 6
            if room < 0 and end > 0:
                break
            end += 1
        if end < len(lines):
            starts = [
                index
                for index in range(end // 2, end + 1)
                if index > 0 and re.match(r"(?:.{6} )? {0,3}[\w-]+\s*\.\s*$", lines[index].shown)
            ]
            end = starts[-1] if starts else end
        if any(line.original.strip() for line in lines[:end]):
            yield lines[:end]
        lines = lines[end:]


def _definitions(part: list[Line], header: list[Line], copybooks: list[CodeFile]) -> list[Line]:
    used = {name.upper() for line in part for name in _NAME.findall(line.original)}
    result = []
    included = (Line(file, n) for file in copybooks for n in range(1, len(file.lines) + 1))
    parent_kept = False
    for line in [*header, *included]:
        definition = _DEFINITION.match(line.original)
        if is_comment(line.original):
            keep = any(char.isalnum() for char in line.original)
        elif definition is None:
            keep = bool(_ALWAYS_USEFUL.search(line.original))
        elif definition["level"] == "88":  # a named value of the field above
            keep = parent_kept or definition["name"].upper() in used
        else:
            keep = parent_kept = definition["name"].upper() in used
        if keep:
            result.append(line)
    return result


def _blocks(files: dict[int, CodeFile], symbols: list[Symbol]) -> list[Block]:
    result = []
    for file_id, file in files.items():
        starts = {symbol.start_line for symbol in symbols if symbol.source_file_id == file_id}
        borders = sorted(starts | {1, len(file.lines) + 1})
        for start, end in pairwise(borders):
            for first in range(start, end, MAX_BLOCK_LINES):
                result.append(Block(file, first, min(first + MAX_BLOCK_LINES, end) - 1))
    return result


def _link(
    codebase: Codebase, files: dict[int, CodeFile], symbols: dict[int, Symbol], edges: list[Edge]
) -> None:
    by_file: dict[CodeFile, list[int]] = defaultdict(list)
    for position, block in enumerate(codebase.blocks):
        by_file[block.file].append(position)
    neighbours: dict[int, set[int]] = defaultdict(set)
    for edge in edges:
        target = symbols.get(edge.target_symbol_id or 0)
        if target is None:
            continue
        source_file = files[symbols[edge.source_symbol_id].source_file_id]
        for source in by_file[source_file]:
            if not codebase.blocks[source].start <= edge.line <= codebase.blocks[source].end:
                continue
            for position in by_file[files[target.source_file_id]]:
                block = codebase.blocks[position]
                if block.start <= target.end_line and block.end >= target.start_line:
                    neighbours[source].add(position)
                    neighbours[position].add(source)
    codebase.neighbours = neighbours


def _load_notes(session: Session, project_id: int, provider: AIProvider) -> list[Note]:
    # A local model saw the code with its secrets, so an external service gets only its own notes.
    rules = session.execute(
        select(BusinessRule.text, BusinessRule.citations, BusinessRule.model)
        .where(
            BusinessRule.project_id == project_id,
            BusinessRule.symbol_id.is_not(None),
            BusinessRule.review_status != "rejected",
        )
        .order_by(BusinessRule.id)
    )
    steps = session.execute(
        select(Finding.text, Finding.citations, Finding.model)
        .where(Finding.project_id == project_id, Finding.kind == "step")
        .order_by(Finding.id)
    )
    return [
        Note(text, frozenset((c["path"], c["line"]) for c in citations))
        for text, citations, model in [*rules, *steps]
        if not provider.is_external or model == provider.model
    ]


def _included_files(
    direct: Sequence[int | None], includes: dict[int, list[int]], symbols: dict[int, Symbol]
) -> list[int]:
    """Copybooks can include other copybooks."""
    result: list[int] = []
    waiting = [symbol_id for symbol_id in direct if symbol_id is not None]
    while waiting:
        file_id = symbols[waiting.pop(0)].source_file_id
        if file_id not in result:
            result.append(file_id)
            waiting += includes[file_id]
    return result


def _ranked(codebase: Codebase, question: str) -> list[int]:
    wanted = _words(question) - _STOP_WORDS
    code = [_words(" ".join(_block_text(block))) for block in codebase.blocks]
    notes = [
        _words(" ".join(note.text for note in codebase.notes if _is_about(note, block)))
        for block in codebase.blocks
    ]
    scores = [0.0] * len(codebase.blocks)
    for word in wanted:
        in_code = [_mentions(word, words) for words in code]
        in_notes = [_mentions(word, words) for words in notes]
        found = sum(a or b for a, b in zip(in_code, in_notes, strict=True))
        rarity = math.log(1 + len(scores) / (1 + found))
        for position in range(len(scores)):
            weight = 1.0 if in_code[position] else _NOTE_WEIGHT if in_notes[position] else 0.0
            scores[position] += rarity * weight
    boosted = [
        score
        + _NEIGHBOUR_WEIGHT * max((scores[n] for n in codebase.neighbours.get(i, ())), default=0.0)
        for i, score in enumerate(scores)
    ]
    return sorted(range(len(boosted)), key=lambda position: -boosted[position])


def _is_about(note: Note, block: Block) -> bool:
    return any(p == block.file.path and block.start <= n <= block.end for p, n in note.places)


def _related_notes(codebase: Codebase, question: str, lines: list[Line]) -> str:
    """The notes that share the most words with the question."""
    wanted = _words(question) - _STOP_WORDS
    numbers = {(line.file.path, line.number): n for n, line in enumerate(lines, 1)}
    scored = []
    for note in codebase.notes:
        words = _words(note.text)
        score = sum(_mentions(word, words) for word in wanted)
        shown = sorted(numbers[place] for place in note.places if place in numbers)
        if score and shown:
            listed = ", ".join(str(number) for number in shown)
            scored.append((score, f"- {note.text} (lines {listed})"))
    scored.sort(key=lambda item: -item[0])
    return "\n".join(dict.fromkeys(text for _, text in scored[:MAX_NOTES]))


def _block_text(block: Block) -> list[str]:
    return [block.file.path, *block.file.lines[block.start - 1 : block.end]]


def _words(text: str) -> set[str]:
    return {word for word in re.findall(r"[a-z]+|\d+", text.lower()) if len(word) >= 3}


def _mentions(word: str, words: set[str]) -> bool:
    """COBOL names are often shortened: "customer" matches CUST, "employees" matches EMPLOYEE."""
    return word in words or any(
        word.startswith(other) or (len(word) >= 4 and other.startswith(word)) for other in words
    )
