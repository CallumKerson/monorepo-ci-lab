import { defineConfig } from "vite";

// Vite 8 bundles with Rolldown by default.
export default defineConfig({
  test: { environment: "happy-dom" },
} as Parameters<typeof defineConfig>[0]);
