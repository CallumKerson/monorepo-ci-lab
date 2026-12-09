import { defineConfig } from "vitest/config";

// The page builds into dist/assets/ and `--ssr src/worker.ts` into
// dist/index.js. assetsDir keeps a second assets/ out of dist/assets/.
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
