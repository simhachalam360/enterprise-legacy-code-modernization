import "@xyflow/react/dist/style.css";

import { Background, Controls, type Edge, MarkerType, type Node, ReactFlow } from "@xyflow/react";
import { useEffect, useMemo, useState } from "react";

import { getGraph, getImpact, type Graph, type GraphNode, type Impact } from "../api/analysis";
import { messageOf } from "../api/projects";
import { SourceLink } from "../components/SourceLink";

const COLUMN = 210;
const ROW = 110;
const PER_ROW = 8;

export function GraphPage({ projectId }: { projectId: number }) {
  const [graph, setGraph] = useState<Graph>();
  const [selected, setSelected] = useState<string>();
  const [impact, setImpact] = useState<Impact>();
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    getGraph(projectId, controller.signal)
      .then(setGraph)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId]);

  useEffect(() => {
    if (!selected) return;
    const controller = new AbortController();
    getImpact(projectId, selected, controller.signal)
      .then(setImpact)
      .catch((reason: unknown) => {
        if (!controller.signal.aborted) setError(messageOf(reason));
      });
    return () => controller.abort();
  }, [projectId, selected]);

  const current = impact?.node === selected ? impact : undefined;
  const drawing = useMemo(() => (graph ? draw(graph, selected, current) : undefined), [
    graph,
    selected,
    current,
  ]);

  if (!graph || !drawing) {
    return <p role={error ? "alert" : "status"}>{error || "Loading…"}</p>;
  }
  const byId = new Map(graph.nodes.map((node) => [node.id, node]));
  const node = selected ? byId.get(selected) : undefined;
  const names = (ids: string[]) => ids.map((id) => byId.get(id)?.name ?? id).join(", ");

  return (
    <>
      <p>
        <a href={`#/projects/${projectId}`}>Back to project</a>
      </p>
      <h1>Dependency graph</h1>
      <p>
        AI-generated. Every link was checked against its source line, but links can be missing.
        Select an item to see what depends on it.
      </p>
      {error && <p role="alert">{error}</p>}
      {graph.nodes.length === 0 ? (
        <p>No results yet. Start the AI analysis on the project page.</p>
      ) : (
        <>
          <label>
            Item{" "}
            <select value={selected ?? ""} onChange={(event) => setSelected(event.target.value)}>
              <option value="" disabled>
                Select…
              </option>
              {graph.nodes.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name} ({kindLabel(item)})
                </option>
              ))}
            </select>
          </label>
          <div className="graph">
            <ReactFlow
              nodes={drawing.nodes}
              edges={drawing.edges}
              nodesDraggable={false}
              nodesConnectable={false}
              onNodeClick={(_event, item) => setSelected(item.id)}
              minZoom={0.05}
              fitView
            >
              <Background />
              <Controls showInteractive={false} />
            </ReactFlow>
          </div>
        </>
      )}
      {node && (
        <section>
          <h2>
            {node.name} ({kindLabel(node)})
          </h2>
          {node.citation && <SourceLink projectId={projectId} citation={node.citation} />}
          {node.complexity && (
            <p>
              Complexity (AI rating): <strong>{node.complexity}</strong>. {node.complexity_reason}
            </p>
          )}
          {current && (
            <p>
              Changing it directly affects: {names(current.direct) || "nothing found"}.
              {current.indirect.length > 0 && ` Indirectly: ${names(current.indirect)}.`}
            </p>
          )}
          <ul>
            {graph.edges
              .filter((edge) => edge.source === node.id || edge.target === node.id)
              .map((edge) => (
                <li key={`${edge.source} ${edge.kind} ${edge.target}`}>
                  {names([edge.source])} {edge.kind} {names([edge.target])}:{" "}
                  {edge.citations.map((citation) => (
                    <span key={citation.line} className="citation">
                      <SourceLink projectId={projectId} citation={citation} />
                    </span>
                  ))}
                </li>
              ))}
          </ul>
        </section>
      )}
      {graph.cycles.length > 0 && (
        <p>Cycles: {graph.cycles.map((cycle) => names(cycle)).join("; ")}</p>
      )}
      {graph.unused.length > 0 && (
        <p>
          Not used by any analyzed program (entry points or unused code): {names(graph.unused)}
        </p>
      )}
    </>
  );
}

function kindLabel(node: GraphNode): string {
  if (node.kind === "data") return "file or table";
  return node.resolved ? node.kind : `${node.kind}, source not found`;
}

function draw(graph: Graph, selected?: string, impact?: Impact): { nodes: Node[]; edges: Edge[] } {
  const affected = new Set(impact ? [...impact.direct, ...impact.indirect] : []);
  const levels = new Map<number, GraphNode[]>();
  for (const node of graph.nodes) {
    levels.set(node.level, [...(levels.get(node.level) ?? []), node]);
  }
  const nodes: Node[] = [];
  let row = 0;
  for (const [, members] of [...levels].sort(([a], [b]) => a - b)) {
    members.forEach((node, index) => {
      const classes = ["node", `node-${node.kind}`];
      if (!node.resolved) classes.push("node-missing");
      if (node.id === selected) classes.push("node-selected");
      if (affected.has(node.id)) classes.push("node-affected");
      nodes.push({
        id: node.id,
        position: { x: (index % PER_ROW) * COLUMN, y: (row + Math.floor(index / PER_ROW)) * ROW },
        data: { label: node.name },
        className: classes.join(" "),
      });
    });
    row += Math.ceil(members.length / PER_ROW);
  }
  const edges = graph.edges.map((edge) => ({
    id: `${edge.source} ${edge.kind} ${edge.target}`,
    source: edge.source,
    target: edge.target,
    label: edge.kind,
    markerEnd: { type: MarkerType.ArrowClosed },
  }));
  return { nodes, edges };
}
