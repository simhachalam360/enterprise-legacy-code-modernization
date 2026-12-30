import type { Citation } from "./analysis";
import { type Job, type Page, request } from "./projects";

export type ReviewStatus = "pending" | "approved" | "rejected";

export interface ProgramSummary {
  id: number;
  name: string;
  citation: Citation;
  summary: string | null;
  pending: number;
  approved: number;
  rejected: number;
}

export interface Understanding {
  model: string;
  external: boolean;
  programs: ProgramSummary[];
  outdated_reviews: number;
  rejected_items: number;
  failed_parts: number;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number | null;
  seconds: number;
}

export interface Statement {
  text: string;
  citations: Citation[];
}

export interface Rule extends Statement {
  id: number;
  status: ReviewStatus;
}

export interface ProgramDetail extends ProgramSummary {
  steps: Statement[];
  rules: Rule[];
}

export interface Question {
  id: number;
  text: string;
  status: "pending" | "answered" | "not_found" | "unproven";
  answer: string | null;
  citations: Citation[];
  outdated: boolean;
  job: Job;
}

export function startUnderstanding(projectId: number) {
  return request<Job>(`/projects/${projectId}/understanding`, { method: "POST" });
}

export function getUnderstanding(projectId: number, signal?: AbortSignal) {
  return request<Understanding>(`/projects/${projectId}/understanding`, { signal });
}

export function getProgram(projectId: number, programId: number, signal?: AbortSignal) {
  return request<ProgramDetail>(`/projects/${projectId}/programs/${programId}`, { signal });
}

export function reviewRule(projectId: number, ruleId: number, status: ReviewStatus) {
  return request<Rule>(`/projects/${projectId}/rules/${ruleId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
}

export function askQuestion(projectId: number, text: string) {
  return request<Question>(`/projects/${projectId}/questions`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text }),
  });
}

export function listQuestions(projectId: number, signal?: AbortSignal) {
  return request<Page<Question>>(`/projects/${projectId}/questions`, { signal });
}
