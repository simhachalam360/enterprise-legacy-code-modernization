import { type Job, request } from "./projects";

export interface Citation {
  file_id: number;
  path: string;
  line: number;
}

export interface AnalysisSummary {
  model: string;
  external: boolean;
  cobol_files: number;
  analyzed_files: number;
  rejected_items: number;
  failed_chunks: number;
  possible_misses: Citation[];
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  seconds: number;
}

export interface GraphNode {
  id: string;
  name: string;
  kind: "program" | "copybook" | "data";
  resolved: boolean;
  citation: Citation | null;
  complexity: "low" | "medium" | "high" | null;
  complexity_reason: string | null;
  level: number;
}

export interface GraphEdge {
  source: string;
  target: string;
  kind: string;
  citations: Citation[];
}

export interface Graph {
  nodes: GraphNode[];
  edges: GraphEdge[];
  cycles: string[][];
  unused: string[];
}

export interface Impact {
  node: string;
  direct: string[];
  indirect: string[];
}

export interface SourceLines {
  path: string;
  total: number;
  start: number;
  lines: string[];
}

export function startAnalysis(projectId: number) {
  return request<Job>(`/projects/${projectId}/analysis`, { method: "POST" });
}

export function getAnalysis(projectId: number, signal?: AbortSignal) {
  return request<AnalysisSummary>(`/projects/${projectId}/analysis`, { signal });
}

export function getGraph(projectId: number, signal?: AbortSignal) {
  return request<Graph>(`/projects/${projectId}/graph`, { signal });
}

export function getImpact(projectId: number, node: string, signal?: AbortSignal) {
  const query = new URLSearchParams({ node });
  return request<Impact>(`/projects/${projectId}/impact?${query}`, { signal });
}

export function getSource(
  projectId: number,
  fileId: number,
  start: number,
  limit: number,
  signal?: AbortSignal,
) {
  return request<SourceLines>(
    `/projects/${projectId}/files/${fileId}/source?start=${start}&limit=${limit}`,
    { signal },
  );
}
