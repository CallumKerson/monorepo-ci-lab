import { describe, expect, it } from "vitest";
import { loadProducts, ProductList } from "./index.ts";

const PRODUCTS = [
  { sku: "MUG-02", name: "Enamel mug", pence: 1200 },
  { sku: "BIS-03", name: "Shortbread", pence: 325 },
];

describe("shop web", () => {
  it("lists products cheapest first", () => {
    const list = ProductList(PRODUCTS);
    expect([...list.querySelectorAll("li")].map((li) => li.dataset.sku)).toEqual([
      "BIS-03",
      "MUG-02",
    ]);
    expect(list.textContent).toContain("Shortbread: £3.25");
  });

  it("loads products from the API", async () => {
    const urls: string[] = [];
    const list = await loadProducts("http://localhost:8080", async (url) => {
      urls.push(url);
      return { json: async () => PRODUCTS };
    });
    expect(urls).toEqual(["http://localhost:8080/products"]);
    expect(list.children).toHaveLength(2);
  });
});
