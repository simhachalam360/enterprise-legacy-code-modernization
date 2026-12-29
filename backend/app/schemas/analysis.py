from pydantic import BaseModel


class Citation(BaseModel):
    file_id: int
    path: str
    line: int


class GraphNode(BaseModel):
    id: str
    name: str
    kind: str  # program, copybook, data
    resolved: bool  # false: the source of this program or copybook was not found
    citation: Citation | None = None
    complexity: str | None = None
    complexity_reason: str | None = None
    level: int = 0


class GraphEdge(BaseModel):
    source: str
    target: str
    kind: str
    citations: list[Citation]


class Graph(BaseModel):
    """AI-generated. Every edge cites source lines, but links can be missing."""

    nodes: list[GraphNode]
    edges: list[GraphEdge]
    cycles: list[list[str]]
    unused: list[str]


class Impact(BaseModel):
    node: str
    direct: list[str]
    indirect: list[str]


class AnalysisSummary(BaseModel):
    model: str  # the model that the next analysis will use
    external: bool
    cobol_files: int
    analyzed_files: int
    rejected_items: int
    failed_chunks: int
    possible_misses: list[Citation]  # lines that look important, but the AI could not explain
    input_tokens: int
    output_tokens: int
    cost_usd: float | None
    seconds: float


class SourceLines(BaseModel):
    path: str
    total: int
    start: int
    lines: list[str]
