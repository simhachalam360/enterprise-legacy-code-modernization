import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, test } from "vitest";

import { App } from "../src/App";

const realFetch = globalThis.fetch;

afterEach(() => {
  cleanup();
  globalThis.fetch = realFetch;
  window.location.hash = "";
});

function open(route: string, replies: Record<string, unknown>) {
  const sent: { key: string; body: unknown }[] = [];
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    const key = `${init?.method ?? "GET"} ${url}`;
    sent.push({ key, body: init?.body ? JSON.parse(init.body as string) : undefined });
    const body = replies[key];
    return new Response(JSON.stringify(body ?? { detail: `No reply for ${key}` }), {
      status: body ? 200 : 404,
    });
  }) as typeof fetch;
  window.location.hash = route;
  render(<App />);
  return sent;
}

const citation = { file_id: 5, path: "src/TAX.cbl", line: 12 };
const program = {
  ...{ id: 3, name: "TAXCALC", citation, summary: "Calculates the tax." },
  ...{ pending: 1, approved: 0, rejected: 0 },
};

test("lists programs with their rules to review", async () => {
  open("/projects/7/programs", {
    "GET /api/projects/7/understanding": { programs: [program], outdated_reviews: 2 },
  });
  const link = await screen.findByText("TAXCALC");
  expect(link.getAttribute("href")).toBe("#/projects/7/programs/3");
  expect(screen.getByText("Calculates the tax.")).toBeTruthy();
  expect(screen.getByText(/2 reviewed rules no longer match/)).toBeTruthy();
});

test("approves a rule after showing its source line", async () => {
  const rule = { id: 9, text: "The tax is 20%.", citations: [citation], status: "pending" };
  const sent = open("/projects/7/programs/3", {
    "GET /api/projects/7/programs/3": {
      ...program,
      steps: [{ text: "Reads the pay.", citations: [citation] }],
      rules: [rule],
    },
    "PATCH /api/projects/7/rules/9": { ...rule, status: "approved" },
  });
  await screen.findByText("The tax is 20%.");
  expect(screen.getAllByText("src/TAX.cbl:12")[1].getAttribute("href")).toBe(
    "#/projects/7/files/5/12",
  );
  fireEvent.click(screen.getByText("Approve"));
  expect(await screen.findByText("Approved")).toBeTruthy();
  expect(sent.at(-1)).toEqual({
    key: "PATCH /api/projects/7/rules/9",
    body: { status: "approved" },
  });
  expect(screen.queryByText("Approve")).toBeNull();
});

test("asks a question and explains answers that are not shown", async () => {
  const done = { id: 1, state: "succeeded", error: null };
  const base = { citations: [], answer: null, outdated: false, job: done };
  const sent = open("/projects/7/questions", {
    "GET /api/projects/7/understanding": { programs: [program] },
    "GET /api/projects/7/questions": {
      total: 3,
      items: [
        {
          ...{ ...base, id: 3, text: "Tax rate?", status: "answered" },
          ...{ answer: "20%.", citations: [citation] },
        },
        { ...base, id: 2, text: "Weather?", status: "not_found" },
        { ...base, id: 1, text: "Bonus?", status: "unproven" },
      ],
    },
    "POST /api/projects/7/questions": { id: 4 },
  });
  expect(await screen.findByText("20%.")).toBeTruthy();
  expect(screen.getByText("src/TAX.cbl:12")).toBeTruthy();
  expect(screen.getByText(/did not find the answer in the code of this project/)).toBeTruthy();
  expect(await screen.findByText(/programs in this project: TAXCALC/)).toBeTruthy();
  expect(screen.getByText(/no source line proves/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Question"), { target: { value: "Who is paid?" } });
  fireEvent.click(screen.getByText("Ask"));
  expect(sent.at(-1)).toEqual({
    key: "POST /api/projects/7/questions",
    body: { text: "Who is paid?" },
  });
});
