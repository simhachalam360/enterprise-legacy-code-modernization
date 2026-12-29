import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeAll, expect, test, vi } from "vitest";

import { App } from "../src/App";

beforeAll(() => {
  // The graph library measures its container, which jsdom does not support.
  vi.stubGlobal(
    "ResizeObserver",
    class {
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  );
});

const realFetch = globalThis.fetch;

afterEach(() => {
  cleanup();
  globalThis.fetch = realFetch;
  window.location.hash = "";
});

function open(route: string, replies: Record<string, unknown>) {
  const sent: string[] = [];
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    sent.push(key);
    const body = replies[key];
    return new Response(JSON.stringify(body ?? { detail: `No reply for ${key}` }), {
      status: body ? 200 : 404,
    });
  }) as typeof fetch;
  window.location.hash = route;
  render(<App />);
  return sent;
}

const citation = { file_id: 5, path: "src/PAY.cbl", line: 12 };

test("starts the analysis and lists possible misses", async () => {
  const summary = {
    model: "local-model",
    external: false,
    cobol_files: 3,
    analyzed_files: 2,
    rejected_items: 4,
    failed_chunks: 0,
    possible_misses: [citation],
    input_tokens: 1,
    output_tokens: 1,
    cost_usd: 0,
    seconds: 9,
  };
  const sent = open("/projects/7", {
    "GET /api/projects/7": {
      ...{ id: 7, name: "Payroll", description: "", local_only: true, file_count: 3 },
      ...{ line_count: 9, size_bytes: 9, languages: [], created_at: "", latest_job: null },
    },
    "GET /api/projects/7/analysis": summary,
    "POST /api/projects/7/analysis": { id: 1 },
    "GET /api/projects/7/files?limit=100&offset=0": { total: 0, items: [] },
  });
  expect(await screen.findByText(/2 of 3 COBOL files analyzed/)).toBeTruthy();
  const link = screen.getByText("src/PAY.cbl:12");
  expect(link.getAttribute("href")).toBe("#/projects/7/files/5/12");
  fireEvent.click(screen.getByText("Analyze again"));
  expect(sent).toContain("POST /api/projects/7/analysis");
});

test("shows what a change affects", async () => {
  const node = { resolved: true, citation: null, complexity: null, complexity_reason: null };
  open("/projects/7/graph", {
    "GET /api/projects/7/graph": {
      nodes: [
        { ...node, id: "s1", name: "MAINPGM", kind: "program", level: 0 },
        { ...node, id: "s2", name: "TAXCALC", kind: "program", level: 1, citation },
        { ...node, id: "program:OLD", name: "OLD", kind: "program", level: 1, resolved: false },
      ],
      edges: [{ source: "s1", target: "s2", kind: "calls", citations: [citation] }],
      cycles: [],
      unused: ["s1"],
    },
    "GET /api/projects/7/impact?node=s2": { node: "s2", direct: ["s1"], indirect: [] },
  });
  fireEvent.change(await screen.findByLabelText("Item"), { target: { value: "s2" } });
  expect(await screen.findByText(/directly affects: MAINPGM/)).toBeTruthy();
  expect(screen.getByText(/OLD \(program, source not found\)/)).toBeTruthy();
});

test("marks the cited line in the source", async () => {
  open("/projects/7/files/5/2", {
    "GET /api/projects/7/files/5/source?start=1&limit=500": {
      path: "src/PAY.cbl",
      total: 3,
      start: 1,
      lines: ["one", "two", "three"],
    },
  });
  await screen.findByText("src/PAY.cbl");
  expect(document.querySelector(".marked")?.textContent).toContain("two");
});
