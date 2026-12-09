// The shop API's client, used only by the shop's own components.
import { formatMoney } from "@mono/ts-core";

/** Must match apps/shop/api/routes.json, the API's contract. */
export const ROUTES = ["GET /products", "GET /products/{sku}", "GET /stats"] as const;
export type Route = (typeof ROUTES)[number];

export interface Product {
  sku: string;
  name: string;
  pence: number;
}

/**
 * The API's base URL, as SHOP_API_URL in the shop's group config gives it,
 * for the CLI and the scenarios. The web app calls the API on its own origin.
 */
export function apiBase(value: string | undefined): string {
  if (value === undefined || !/^https?:\/\/[^/]+/.test(value)) {
    throw new Error(`not an http(s) URL: ${value}`);
  }
  return value;
}

/**
 * The URL of a route under `base`, an absolute URL or a same-origin path such
 * as "/api". The route's path is appended to the base's, never replaces it.
 */
export function urlFor(base: string, route: Route, params: Record<string, string> = {}): string {
  const path = route.split(" ")[1].replace(/\{(\w+)\}/g, (_, key: string) => {
    const value = params[key];
    if (value === undefined) throw new Error(`missing parameter: ${key}`);
    return encodeURIComponent(value);
  });
  let end = base.length;
  while (end > 0 && base[end - 1] === "/") end--;
  return base.slice(0, end) + path;
}

export function parseProducts(body: unknown): Product[] {
  if (!Array.isArray(body)) throw new Error("expected a list of products");
  return body.map((item: unknown): Product => {
    if (typeof item === "object" && item !== null && "sku" in item && "name" in item) {
      const { sku, name } = item;
      const pence = "pence" in item ? item.pence : undefined;
      if (typeof sku === "string" && typeof name === "string" && typeof pence === "number") {
        if (Number.isInteger(pence)) return { sku, name, pence };
      }
    }
    throw new Error(`not a product: ${JSON.stringify(item)}`);
  });
}

export function priceLabel(product: Product): string {
  return `${product.name}: ${formatMoney(product.pence)}`;
}
