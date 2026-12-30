import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { App } from "../src/App";

type Reply = [status: number, body: unknown];

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.location.hash = "";
});

function stubApi(handler: (method: string, url: string) => Reply) {
  vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
    const [status, body] = handler(init?.method ?? "GET", url);
    return new Response(status === 204 ? null : JSON.stringify(body), { status });
  });
}

function project(overrides: object = {}) {
  return {
    id: 7,
    name: "Payroll",
    description: "",
    file_count: 0,
    line_count: 0,
    size_bytes: 0,
    languages: [],
    created_at: "2026-12-26T10:00:00Z",
    latest_job: null,
    ...overrides,
  };
}

function open(route: string) {
  window.location.hash = route;
  render(<App />);
}

test("creates a project and opens it", async () => {
  stubApi((method, url) => {
    if (method === "POST") return [201, project()];
    if (url === "/api/projects/7") return [200, project()];
    return [200, { total: 0, items: [] }];
  });
  open("/projects");
  await screen.findByText(/No projects yet/);
  fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Payroll" } });
  fireEvent.click(screen.getByText("Create project"));
  expect(await screen.findByRole("heading", { name: "Payroll" })).toBeTruthy();
});

test("uploads a ZIP and shows the inventory when the job finishes", async () => {
  let polls = -1;
  stubApi((method, url) => {
    if (method === "POST") {
      polls = 0;
      return [202, {}];
    }
    if (url === "/api/projects/7/analysis") return [404, { detail: "Not part of this test." }];
    if (url.startsWith("/api/projects/7/files")) {
      const file = { id: 1, path: "src/PAY.cbl", language: "cobol", size_bytes: 9 };
      return [200, { total: 1, items: [{ ...file, line_count: 45, sha256: "ab".repeat(32) }] }];
    }
    if (polls < 0) return [200, project()];
    polls += 1;
    const job = { id: 1, type: "inventory", state: "running", progress: 40, error: null };
    if (polls < 2) return [200, project({ latest_job: job })];
    return [200, project({ file_count: 1, latest_job: { ...job, state: "succeeded" } })];
  });
  open("/projects/7");
  const input = await screen.findByLabelText(/Source code/);
  fireEvent.change(input, { target: { files: [new File(["x"], "code.zip")] } });
  fireEvent.submit(input.closest("form")!);
  expect(await screen.findByText("Reading files: 40%")).toBeTruthy();
  expect(await screen.findByText("src/PAY.cbl", {}, { timeout: 3000 })).toBeTruthy();
});

test("shows why an upload failed and retries it", async () => {
  let state = "failed";
  const failed = { id: 3, type: "inventory", progress: 0, error: "No COBOL found." };
  stubApi((method) => {
    if (method === "POST") state = "queued";
    return [200, project({ latest_job: { ...failed, state } })];
  });
  open("/projects/7");
  expect(await screen.findByText(/No COBOL found/)).toBeTruthy();
  fireEvent.click(screen.getByText("Retry"));
  await waitFor(() => expect(screen.getByText(/Waiting for the worker/)).toBeTruthy());
});

test("shows an API error", async () => {
  stubApi(() => [404, { detail: "Project not found." }]);
  open("/projects/99");
  expect((await screen.findByRole("alert")).textContent).toBe("Project not found.");
});
