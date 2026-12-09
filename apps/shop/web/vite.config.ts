import { defineConfig } from "vitest/config";

// Two builds make the web Worker's bundle in dist/: the page (`vite build`)
// into dist/assets/, the Worker's static assets, and the Worker itself
// (`vite build --ssr src/worker.ts`) into dist/index.js, one ES module with
// its imports bundled in. The page's own files go at the top of dist/assets/
// (assetsDir), not in a second assets/ inside it.
export default defineConfig(({ isSsrBuild }) => ({
  build: isSsrBuild
    ? {
        outDir: "dist",
        emptyOutDir: false,
        rolldownOptions: { output: { entryFileNames: "index.js" } },
      }
    : { outDir: "dist/assets", assetsDir: "" },
  ssr: { target: "webworker", noExternal: true },
  test: { environment: "happy-dom" },
}));
