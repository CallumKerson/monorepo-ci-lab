import { expect, it } from "vitest";
import { OrderSummary, PriceTag } from "./index.ts";

it("renders a price tag", () => {
  expect(PriceTag({ label: "Total", pence: 1500 }).textContent).toBe("Total: £15.00");
});

it("renders an order summary", () => {
  const order = { id: "7", items: [{ sku: "x", price: 100, quantity: 2 }] };
  expect(OrderSummary({ order }).textContent).toBe("Order 7: £2.00");
});
