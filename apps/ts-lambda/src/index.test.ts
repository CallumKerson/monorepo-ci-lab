import { expect, it } from "vitest";
import { handler } from "./index.ts";

it("returns the formatted total", async () => {
  const order = { id: "1", items: [{ sku: "a", price: 199, quantity: 3 }] };
  expect(await handler({ order })).toEqual({ statusCode: 200, body: "£5.97" });
});

it("handles empty orders", async () => {
  expect((await handler({ order: { id: "2", items: [] } })).body).toBe("£0.00");
});
