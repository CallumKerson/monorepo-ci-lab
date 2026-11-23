import { describe, expect, it } from "vitest";
import { formatMoney, orderTotal, slugify } from "./index.ts";

describe("ts-core", () => {
  it("totals an order", () => {
    expect(orderTotal({ id: "1", items: [{ sku: "a", price: 250, quantity: 2 }] })).toBe(500);
  });
  it("formats money", () => {
    expect(formatMoney(1234)).toBe("£12.34");
  });
  it("slugifies", () => {
    expect(slugify("  Hello, World! ")).toBe("hello-world");
  });
});
