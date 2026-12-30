export type Language = "cobol" | "copybook" | "jcl" | "sql" | "bms";
export type FileFilter = Language | "other";

export interface Job {
  id: number;
  type: "inventory" | "analysis" | "understanding" | "question";
  state: "queued" | "running" | "succeeded" | "failed";
  progress: number;
  error: string | null;
}

export interface ProjectSummary {
  id: number;
  name: string;
  description: string;
  local_only: boolean;
  file_count: number;
  created_at: string;
}

export interface ProjectDetail extends ProjectSummary {
  line_count: number;
  size_bytes: number;
  languages: { language: Language | null; files: number; lines: number }[];
  latest_job: Job | null;
}

export interface SourceFile {
  id: number;
  path: string;
  language: Language | null;
  size_bytes: number;
  line_count: number;
  sha256: string;
}

export interface Page<T> {
  total: number;
  items: T[];
}

export const PAGE_SIZE = 100;

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init);
  if (!response.ok) throw new Error(await errorMessage(response));
  return (response.status === 204 ? undefined : await response.json()) as T;
}

async function errorMessage(response: Response): Promise<string> {
  if (response.status === 413) return "The file is too large.";
  try {
    const { detail } = (await response.json()) as { detail: unknown };
    if (typeof detail === "string") return detail;
  } catch {
    // Not JSON, for example when the API is not running.
  }
  return response.status === 422
    ? "Check the values you entered."
    : `The API answered with status ${response.status}. Check that the backend is running.`;
}

export function listProjects(offset: number, signal?: AbortSignal) {
  return request<Page<ProjectSummary>>(`/projects?limit=${PAGE_SIZE}&offset=${offset}`, { signal });
}

export function createProject(name: string, description: string) {
  return request<ProjectDetail>("/projects", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, description }),
  });
}

export function getProject(id: number, signal?: AbortSignal) {
  return request<ProjectDetail>(`/projects/${id}`, { signal });
}

export function setLocalOnly(id: number, value: boolean) {
  return request<ProjectDetail>(`/projects/${id}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ local_only: value }),
  });
}

export function deleteProject(id: number) {
  return request<void>(`/projects/${id}`, { method: "DELETE" });
}

export function uploadArchive(id: number, file: File) {
  const body = new FormData();
  body.append("file", file);
  return request<Job>(`/projects/${id}/upload`, { method: "POST", body });
}

export function retryJob(id: number) {
  return request<Job>(`/jobs/${id}/retry`, { method: "POST" });
}

export function listFiles(
  id: number,
  filter: FileFilter | "",
  offset: number,
  signal?: AbortSignal,
) {
  const query = new URLSearchParams({ limit: String(PAGE_SIZE), offset: String(offset) });
  if (filter) query.set("language", filter);
  return request<Page<SourceFile>>(`/projects/${id}/files?${query}`, { signal });
}

export function messageOf(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}
