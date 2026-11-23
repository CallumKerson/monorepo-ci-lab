import { describe, expect, it } from "vitest";
import { z } from "zod";
import { type OrderStore, type Request, route } from "./api.ts";

const tea = { sku: "TEA-1", price: 350, quantity: 2, vatRate: "zero" };
const mug = { sku: "MUG-1", price: 800, quantity: 1 };

function call(request: Request, store: OrderStore = new Map()) {
  const response = route(request, store);
  return {
    status: response.statusCode,
    body: z.record(z.string(), z.unknown()).parse(JSON.parse(response.body)),
  };
}

function post(path: string, body: unknown, store?: OrderStore) {
  return call({ method: "POST", path, body: JSON.stringify(body) }, store);
}

describe("routing", () => {
  it("answers health checks", () => {
    expect(call({ method: "get", path: "/health" })).toEqual({ status: 200, body: { ok: true } });
  });

  it.each([
    [{ method: "GET", path: "/quotes" }, 405],
    [{ method: "DELETE", path: "/orders" }, 405],
    [{ method: "GET", path: "/nope" }, 404],
    [{ method: "POST", path: "/quotes", body: "{" }, 400],
  ])("rejects %j with %i", (request, status) => {
    expect(call(request).status).toBe(status);
  });
});

describe("quotes", () => {
  it("prices a cart", () => {
    expect(post("/quotes", { lines: [tea, mug] })).toEqual({
      status: 200,
      body: { subtotal: 1500, discount: 0, vat: 133, total: 1500 },
    });
  });

  it("applies a promo code", () => {
    expect(post("/quotes", { lines: [mug], promo: "save10" }).body["total"]).toBe(720);
  });

  it("explains a bad promo code", () => {
    expect(post("/quotes", { lines: [mug], promo: "free" })).toEqual({
      status: 422,
      body: { title: "Invalid promo code", detail: "not a promo code: free" },
    });
  });

  it("rejects a line the schema accepts but cart rules do not", () => {
    expect(post("/quotes", { lines: [{ ...mug, sku: "x" }] }).status).toBe(422);
  });

  it("reports schema errors per field", () => {
    const { status, body } = post("/quotes", { lines: [{ ...mug, price: -1 }] });
    expect(status).toBe(400);
    expect(JSON.stringify(body["detail"])).toContain("lines");
  });

  it("needs at least one line", () => {
    expect(post("/quotes", { lines: [] }).status).toBe(400);
  });
});

describe("orders", () => {
  it("stores an order", () => {
    const store: OrderStore = new Map();
    const { status, body } = post("/orders", { lines: [mug], email: "a@example.com" }, store);
    expect(status).toBe(201);
    expect(store.get(String(body["id"]))).toEqual({ email: "a@example.com", total: 800 });
  });

  it("replays an idempotent retry", () => {
    const store: OrderStore = new Map();
    const order = {
      lines: [tea],
      email: "b@example.com",
      idempotencyKey: crypto.randomUUID(),
    };
    expect(post("/orders", order, store).status).toBe(201);
    const retry = post("/orders", order, store);
    expect(retry.status).toBe(200);
    expect(retry.body["replayed"]).toBe(true);
    expect(store.size).toBe(1);
  });

  it("validates the email", () => {
    expect(post("/orders", { lines: [mug], email: "nope" }).status).toBe(400);
  });
});
