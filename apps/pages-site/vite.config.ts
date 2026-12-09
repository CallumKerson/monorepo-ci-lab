import { defineConfig } from "vite";

export default defineConfig({
  // Relative, so the site works under the Pages path without naming it.
  base: "./",
  test: { environment: "happy-dom" },
} as Parameters<typeof defineConfig>[0]);
