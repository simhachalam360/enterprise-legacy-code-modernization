"""The program-level dependency graph, built from the stored symbols and edges."""

import networkx as nx
from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from app.errors import NotFoundError
from app.models import Edge, Finding, SourceFile, Symbol
from app.schemas.analysis import Citation, Graph, GraphEdge, GraphNode, Impact

_MISSING_KIND = {"calls": "program", "includes": "copybook", "reads": "data", "writes": "data"}


def load_graph(session: Session, project_id: int) -> Graph:
    symbols = session.execute(
        select(Symbol, SourceFile.path)
        .join(SourceFile, Symbol.source_file_id == SourceFile.id)
        .where(SourceFile.project_id == project_id, Symbol.kind != "paragraph")
        .order_by(Symbol.name, Symbol.id)
    ).all()
    findings = {
        finding.symbol_id: finding
        for finding in session.scalars(
            select(Finding).where(Finding.project_id == project_id, Finding.kind == "complexity")
        )
    }
    nodes: dict[str, GraphNode] = {}
    owners: dict[int, list[Symbol]] = {}
    for symbol, path in symbols:
        finding = findings.get(symbol.id)
        nodes[f"s{symbol.id}"] = GraphNode(
            id=f"s{symbol.id}",
            name=symbol.name,
            kind=symbol.kind,
            resolved=True,
            citation=Citation(file_id=symbol.source_file_id, path=path, line=symbol.start_line),
            complexity=finding.rating if finding else None,
            complexity_reason=finding.text if finding else None,
        )
        owners.setdefault(symbol.source_file_id, []).append(symbol)

    source = aliased(Symbol)
    edges: dict[tuple[str, str, str], GraphEdge] = {}
    rows = session.execute(
        select(Edge, source.source_file_id, SourceFile.path)
        .join(source, Edge.source_symbol_id == source.id)
        .join(SourceFile, source.source_file_id == SourceFile.id)
        .where(SourceFile.project_id == project_id, Edge.kind != "performs")
        .order_by(Edge.id)
    )
    for edge, file_id, path in rows:
        owner = next(
            (s for s in owners.get(file_id, []) if s.start_line <= edge.line <= s.end_line), None
        )
        if owner is None:
            continue
        if edge.target_symbol_id is not None:
            target = f"s{edge.target_symbol_id}"
        else:
            kind = _MISSING_KIND[edge.kind]
            target = f"{kind}:{edge.target_name}"
            nodes.setdefault(
                target,
                GraphNode(id=target, name=edge.target_name, kind=kind, resolved=kind == "data"),
            )
        key = (f"s{owner.id}", target, edge.kind)
        if key not in edges:
            edges[key] = GraphEdge(source=key[0], target=target, kind=edge.kind, citations=[])
        edges[key].citations.append(Citation(file_id=file_id, path=path, line=edge.line))

    graph = _digraph(list(nodes), list(edges.values()))
    for level, ids in enumerate(_levels(graph)):
        for node_id in ids:
            nodes[node_id].level = level
    return Graph(
        nodes=list(nodes.values()),
        edges=list(edges.values()),
        cycles=[
            sorted(component)
            for component in nx.strongly_connected_components(graph)
            if len(component) > 1 or graph.has_edge(*(list(component) * 2))
        ],
        unused=[
            node.id
            for node in nodes.values()
            if node.citation and not any(p != node.id for p in graph.predecessors(node.id))
        ],
    )


def find_impact(session: Session, project_id: int, node_id: str) -> Impact:
    """Everything that depends on a node, directly or through others."""
    data = load_graph(session, project_id)
    graph = _digraph([node.id for node in data.nodes], data.edges)
    if node_id not in graph:
        raise NotFoundError("This item is not in the graph.")
    direct = set(graph.predecessors(node_id)) - {node_id}
    return Impact(
        node=node_id, direct=sorted(direct), indirect=sorted(nx.ancestors(graph, node_id) - direct)
    )


def _digraph(nodes: list[str], edges: list[GraphEdge]) -> nx.DiGraph[str]:
    graph: nx.DiGraph[str] = nx.DiGraph()
    graph.add_nodes_from(nodes)
    graph.add_edges_from((edge.source, edge.target) for edge in edges)
    return graph


def _levels(graph: nx.DiGraph[str]) -> list[list[str]]:
    """Rows for drawing: callers above what they use. A cycle shares one row."""
    condensed = nx.condensation(graph)
    return [
        [node for component in generation for node in condensed.nodes[component]["members"]]
        for generation in nx.topological_generations(condensed)
    ]
