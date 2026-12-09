// The web Worker: serves the Vite build as static assets and forwards
// /api/* to the API Worker through a service binding, so the browser sees
// one origin. Built on its own by `vite build --ssr` (vite.config.ts).
import { API_BASE } from "./api.ts";

/** A Worker binding: the static assets, or another Worker. */
interface Fetcher {
  fetch(request: Request): Promise<Response>;
}

export interface Env {
  /** Service binding to the API Worker, shop-api-<environment>. */
  SHOP_API: Fetcher;
  /** The site's static assets (the Vite build). */
  ASSETS: Fetcher;
}

export default {
  fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname === API_BASE || url.pathname.startsWith(`${API_BASE}/`)) {
      url.pathname = url.pathname.slice(API_BASE.length) || "/";
      return env.SHOP_API.fetch(new Request(url, request));
    }
    return env.ASSETS.fetch(request);
  },
};
