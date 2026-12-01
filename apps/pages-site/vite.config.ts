import { defineConfig } from "vite";

export default defineConfig({
  // Relative asset paths, so the site works under the repository's Pages
  // path (/monorepo-ci-lab/) without naming it.
  base: "./",
  test: { environment: "happy-dom" },
} as Parameters<typeof defineConfig>[0]);
