import { describe, expect, it } from "vitest";
import {
  addLine,
  bestDiscount,
  discountFor,
  type Line,
  parsePromo,
  removeLine,
  roundPence,
  totals,
  validateLine,
  vatIncluded,
} from "./cart.ts";

const tea: Line = { sku: "TEA-1", price: 350, quantity: 2, vatRate: "zero" };
const mug: Line = { sku: "MUG-1", price: 800, quantity: 1 };
const cake: Line = { sku: "CAKE-1", price: 250, quantity: 6, vatRate: "standard" };

describe("roundPence", () => {
  it.each([
    [2.5, 2],
    [3.5, 4],
    [2.4, 2],
    [2.6, 3],
    [-0.5, 0],
  ])("rounds %d to %d", (input, expected) => {
    expect(roundPence(input)).toBe(expected);
  });
});

describe("discounts", () => {
  it("applies a percentage over a minimum spend", () => {
    expect(discountFor([mug], { kind: "percent", percent: 10, minSpend: 500 })).toBe(80);
    expect(discountFor([tea], { kind: "percent", percent: 10, minSpend: 1000 })).toBe(0);
  });

  it("caps a fixed discount at the spend", () => {
    expect(discountFor([tea], { kind: "fixed", pence: 1000 })).toBe(700);
  });

  it("gives multibuy items free per complete group", () => {
    expect(discountFor([cake], { kind: "multibuy", sku: "CAKE-1", buy: 2, free: 1 })).toBe(500);
    expect(discountFor([tea], { kind: "multibuy", sku: "CAKE-1", buy: 2, free: 1 })).toBe(0);
  });

  it("picks the best single offer", () => {
    const offers = [
      { kind: "percent", percent: 5 },
      { kind: "fixed", pence: 200 },
    ] as const;
    expect(bestDiscount([mug, cake], offers)).toBe(200);
  });
});

describe("VAT", () => {
  it("extracts VAT from a gross price", () => {
    expect(vatIncluded(1200, "standard")).toBe(200);
    expect(vatIncluded(105, "reduced")).toBe(5);
    expect(vatIncluded(700, "zero")).toBe(0);
  });
});

describe("totals", () => {
  it("adds up an undiscounted cart", () => {
    expect(totals([tea, mug])).toEqual({ subtotal: 1500, discount: 0, vat: 133, total: 1500 });
  });

  it("spreads a discount across VAT rates", () => {
    const result = totals([tea, mug], [{ kind: "fixed", pence: 300 }]);
    expect(result.total).toBe(1200);
    expect(result.vat).toBe(107);
  });

  it("handles an empty cart", () => {
    expect(totals([])).toEqual({ subtotal: 0, discount: 0, vat: 0, total: 0 });
  });
});

describe("parsePromo", () => {
  it("reads a plain code", () => {
    expect(parsePromo(" spring15 ")).toEqual({ ok: true, value: { kind: "percent", percent: 15 } });
  });

  it("reads a minimum spend", () => {
    expect(parsePromo("SAVE10-MIN50")).toEqual({
      ok: true,
      value: { kind: "percent", percent: 10, minSpend: 5000 },
    });
  });

  it.each(["", "X1", "SAVE", "SAVE100", "SAVE0"])("rejects %j", (code) => {
    expect(parsePromo(code).ok).toBe(false);
  });
});

describe("editing lines", () => {
  it("merges a repeated SKU", () => {
    expect(addLine([tea], { ...tea, quantity: 3 })).toEqual([{ ...tea, quantity: 5 }]);
    expect(addLine([tea], mug)).toEqual([tea, mug]);
  });

  it("removes some or all of a line", () => {
    expect(removeLine([tea, mug], "TEA-1", 1)).toEqual([{ ...tea, quantity: 1 }, mug]);
    expect(removeLine([tea, mug], "TEA-1")).toEqual([mug]);
  });

  it("validates a line", () => {
    expect(validateLine(tea).ok).toBe(true);
    expect(validateLine({ ...tea, sku: "x" })).toEqual({ ok: false, error: "bad SKU: x" });
    expect(validateLine({ ...tea, price: 1.5 }).ok).toBe(false);
    expect(validateLine({ ...tea, quantity: 0 }).ok).toBe(false);
  });
});
