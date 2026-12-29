import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";

import { App } from "../src/App";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function stubApi(status: number, body: unknown) {
  vi.stubGlobal("fetch", async () => new Response(JSON.stringify(body), { status }));
}

test("shows a healthy API", async () => {
  stubApi(200, { status: "ok", database: "ok", version: "0.1.0" });
  render(<App />);
  expect(await screen.findByText("API is healthy (version 0.1.0).")).toBeTruthy();
});

test("shows a database failure", async () => {
  stubApi(503, { status: "error", database: "error", version: "0.1.0" });
  render(<App />);
  expect(await screen.findByText(/cannot reach the database/)).toBeTruthy();
});

test("shows an unreachable API", async () => {
  // The development proxy answers 500 when the backend is not running.
  stubApi(500, "");
  render(<App />);
  expect(await screen.findByText(/Cannot reach the API/)).toBeTruthy();
});
