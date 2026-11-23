import { expect, it } from "vitest";
import { CartTable } from "./index.ts";

const lines = [
  { sku: "TEA-1", price: 350, quantity: 2, vatRate: "zero" as const },
  { sku: "MUG-1", price: 800, quantity: 1 },
];

it("renders one row per line", () => {
  const table = CartTable({ lines });
  const rows = Array.from(table.querySelectorAll("tbody tr"), (r) => r.getAttribute("data-sku"));
  expect(rows).toEqual(["TEA-1", "MUG-1"]);
  expect(table.querySelector("tbody tr td:nth-child(3)")?.textContent).toBe("£7.00");
});

it("shows the discount only when there is one", () => {
  const plain = CartTable({ lines }).tFoot!.textContent;
  expect(plain).not.toContain("Discount");
  const discounted = CartTable({ lines, discounts: [{ kind: "fixed", pence: 300 }] });
  expect(Array.from(discounted.querySelectorAll("tfoot tr"), (r) => r.textContent)).toEqual([
    "Subtotal£15.00",
    "Discount-£3.00",
    "Total£12.00",
    "Includes VAT£1.07",
  ]);
});
