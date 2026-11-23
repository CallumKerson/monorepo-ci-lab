import { expect, it } from "vitest";
import { App } from "./app.ts";

it("renders one summary per order", () => {
  const orders = [
    { id: "1", items: [{ sku: "a", price: 100, quantity: 1 }] },
    { id: "2", items: [] },
  ];
  const app = App(orders);
  expect(app.id).toBe("order-dashboard");
  expect(app.querySelectorAll("section")).toHaveLength(2);
});
