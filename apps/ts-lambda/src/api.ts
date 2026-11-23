/** An HTTP API for quotes and orders, as one Lambda behind API Gateway. */
import {
  type Discount,
  type Line,
  parsePromo,
  type Totals,
  totals,
  validateLine,
} from "@mono/ts-core";
import { z } from "zod";

export interface Request {
  method: string;
  path: string;
  body?: string;
  headers?: Record<string, string>;
}

export interface Response {
  statusCode: number;
  headers: Record<string, string>;
  body: string;
}

const LineSchema = z.object({
  sku: z.string().min(1),
  price: z.number().int().nonnegative(),
  quantity: z.number().int().positive(),
  vatRate: z.enum(["standard", "reduced", "zero"]).optional(),
});

const QuoteSchema = z.object({
  lines: z.array(LineSchema).min(1).max(100),
  promo: z.string().optional(),
});

const OrderSchema = QuoteSchema.extend({
  email: z.email(),
  idempotencyKey: z.string().uuid().optional(),
});

export type Quote = z.infer<typeof QuoteSchema>;

function json(statusCode: number, body: unknown): Response {
  return {
    statusCode,
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  };
}

function problem(statusCode: number, title: string, detail?: unknown): Response {
  return json(statusCode, { title, ...(detail === undefined ? {} : { detail }) });
}

function parseBody(body: string | undefined): { ok: true; value: unknown } | { ok: false } {
  try {
    return { ok: true, value: JSON.parse(body ?? "") as unknown };
  } catch {
    return { ok: false };
  }
}

/** Check lines against the cart rules, then price them with any promo code. */
export function priceQuote(quote: Quote): Totals | Response {
  const lines: Line[] = [];
  for (const line of quote.lines) {
    const checked = validateLine(line);
    if (!checked.ok) return problem(422, "Invalid line", checked.error);
    lines.push(checked.value);
  }
  const discounts: Discount[] = [];
  if (quote.promo !== undefined) {
    const promo = parsePromo(quote.promo);
    if (!promo.ok) return problem(422, "Invalid promo code", promo.error);
    discounts.push(promo.value);
  }
  return totals(lines, discounts);
}

function isResponse(value: Totals | Response): value is Response {
  return "statusCode" in value;
}

export type OrderStore = Map<string, { email: string; total: number }>;

let nextId = 1;

export function placeOrder(body: unknown, store: OrderStore): Response {
  const parsed = OrderSchema.safeParse(body);
  if (!parsed.success) return problem(400, "Invalid order", z.flattenError(parsed.error));
  const { email, idempotencyKey, ...quote } = parsed.data;
  if (idempotencyKey !== undefined && store.has(idempotencyKey)) {
    return json(200, { id: idempotencyKey, ...store.get(idempotencyKey), replayed: true });
  }
  const priced = priceQuote(quote);
  if (isResponse(priced)) return priced;
  const { total } = priced;
  const id = idempotencyKey ?? `order-${nextId++}`;
  store.set(id, { email, total });
  return json(201, { id, email, total });
}

export function route(request: Request, store: OrderStore): Response {
  const key = `${request.method.toUpperCase()} ${request.path}`;
  if (key === "GET /health") return json(200, { ok: true });
  if (key !== "POST /quotes" && key !== "POST /orders") {
    const known = ["/health", "/quotes", "/orders"].includes(request.path);
    return known ? problem(405, "Method not allowed") : problem(404, "Not found");
  }
  const body = parseBody(request.body);
  if (!body.ok) return problem(400, "Body is not JSON");
  if (key === "POST /orders") return placeOrder(body.value, store);
  const quote = QuoteSchema.safeParse(body.value);
  if (!quote.success) return problem(400, "Invalid quote", z.flattenError(quote.error));
  const priced = priceQuote(quote.data);
  return isResponse(priced) ? priced : json(200, priced);
}
