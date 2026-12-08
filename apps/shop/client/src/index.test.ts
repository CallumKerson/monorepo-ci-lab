import { describe, expect, it } from "vitest";
import contract from "../../api/routes.json" with { type: "json" };
import { apiBase, parseProducts, priceLabel, ROUTES, urlFor } from "./index.ts";

// mise sets SHOP_API_URL from the group config, apps/shop/.config/mise.toml.
// No project here has Node's types, so declare the part this reads.
declare const process: { env: Record<string, string | undefined> };

describe("shop client", () => {
  it("takes the API's base URL from the group config", () => {
    expect(apiBase(process.env.SHOP_API_URL)).toMatch(/^http/);
    expect(() => apiBase("localhost:8080")).toThrow("not an http(s) URL");
  });

  it("knows exactly the API's routes", () => {
    expect(ROUTES).toEqual(contract);
  });

  it("fills route parameters", () => {
    expect(urlFor("http://localhost:8080", "GET /products/{sku}", { sku: "TEA 01" })).toBe(
      "http://localhost:8080/products/TEA%2001",
    );
    expect(() => urlFor("http://x", "GET /products/{sku}")).toThrow("missing parameter: sku");
  });

  it("keeps a base's path, so the API can sit under a same-origin prefix", () => {
    expect(urlFor("/api", "GET /products")).toBe("/api/products");
    expect(urlFor("https://shop.example/api/", "GET /stats")).toBe(
      "https://shop.example/api/stats",
    );
  });

  it("parses products and rejects anything else", () => {
    const products = parseProducts([{ sku: "MUG-02", name: "Enamel mug", pence: 1200 }]);
    expect(products.map(priceLabel)).toEqual(["Enamel mug: £12.00"]);
    expect(() => parseProducts([{ sku: "X" }])).toThrow("not a product");
    expect(() => parseProducts({})).toThrow("expected a list");
  });
});
