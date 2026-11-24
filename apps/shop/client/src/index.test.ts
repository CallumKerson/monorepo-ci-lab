import { describe, expect, it } from "vitest";
import contract from "../../api/routes.json" with { type: "json" };
import { parseProducts, priceLabel, ROUTES, urlFor } from "./index.ts";

describe("shop client", () => {
  it("knows exactly the API's routes", () => {
    expect(ROUTES).toEqual(contract);
  });

  it("fills route parameters", () => {
    expect(urlFor("http://localhost:8080", "GET /products/{sku}", { sku: "TEA 01" })).toBe(
      "http://localhost:8080/products/TEA%2001",
    );
    expect(() => urlFor("http://x", "GET /products/{sku}")).toThrow("missing parameter: sku");
  });

  it("parses products and rejects anything else", () => {
    const products = parseProducts([{ sku: "MUG-02", name: "Enamel mug", pence: 1200 }]);
    expect(products.map(priceLabel)).toEqual(["Enamel mug: £12.00"]);
    expect(() => parseProducts([{ sku: "X" }])).toThrow("not a product");
    expect(() => parseProducts({})).toThrow("expected a list");
  });
});
