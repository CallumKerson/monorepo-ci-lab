// Where the browser finds the API: a path on the web Worker's own origin,
// which the Worker forwards to the API Worker (src/worker.ts). So the page
// needs no per-environment URL, and no CORS.
export const API_BASE = "/api";
