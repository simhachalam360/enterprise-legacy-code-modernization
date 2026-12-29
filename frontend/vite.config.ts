import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

export default defineConfig(({ mode }) => {
  // Settings live in the project root .env, shared with the backend.
  const env = loadEnv(mode, "..", "API_");
  const target = env.API_PROXY_TARGET || "http://127.0.0.1:8000";
  return {
    plugins: [react()],
    server: { port: 5173, strictPort: true, proxy: { "/health": target, "/api": target } },
    test: { environment: "jsdom", include: ["tests/**/*.test.tsx"] },
  };
});
