/** Shopping cart pricing in integer pence, so totals never drift. */

export interface Line {
  sku: string;
  price: number;
  quantity: number;
  vatRate?: VatRate;
}

export type VatRate = "standard" | "reduced" | "zero";

export const VAT_RATES: Record<VatRate, number> = { standard: 0.2, reduced: 0.05, zero: 0 };

export type Discount =
  | { kind: "percent"; percent: number; minSpend?: number }
  | { kind: "fixed"; pence: number; minSpend?: number }
  | { kind: "multibuy"; sku: string; buy: number; free: number };

export interface Totals {
  subtotal: number;
  discount: number;
  vat: number;
  total: number;
}

export type Result<T> = { ok: true; value: T } | { ok: false; error: string };

export function lineTotal(line: Line): number {
  return line.price * line.quantity;
}

export function subtotal(lines: readonly Line[]): number {
  return lines.reduce((sum, line) => sum + lineTotal(line), 0);
}

/** Round half to even, as HMRC allows and as Python's Decimal does by default. */
export function roundPence(value: number): number {
  const floor = Math.floor(value);
  const diff = value - floor;
  if (Math.abs(diff - 0.5) < 1e-9) return floor % 2 === 0 ? floor : floor + 1;
  return Math.round(value);
}

export function discountFor(lines: readonly Line[], discount: Discount): number {
  const spend = subtotal(lines);
  switch (discount.kind) {
    case "percent":
      return spend >= (discount.minSpend ?? 0) ? roundPence((spend * discount.percent) / 100) : 0;
    case "fixed":
      return spend >= (discount.minSpend ?? 0) ? Math.min(discount.pence, spend) : 0;
    default: {
      const line = lines.find((l) => l.sku === discount.sku);
      if (!line) return 0;
      const groups = Math.floor(line.quantity / (discount.buy + discount.free));
      return groups * discount.free * line.price;
    }
  }
}

/** The best single discount: offers do not stack. */
export function bestDiscount(lines: readonly Line[], discounts: readonly Discount[]): number {
  return discounts.reduce((best, d) => Math.max(best, discountFor(lines, d)), 0);
}

/** VAT included in a gross amount, as on a UK receipt. */
export function vatIncluded(gross: number, rate: VatRate): number {
  const r = VAT_RATES[rate];
  return roundPence(gross - gross / (1 + r));
}

export function totals(lines: readonly Line[], discounts: readonly Discount[] = []): Totals {
  const sub = subtotal(lines);
  const discount = bestDiscount(lines, discounts);
  const total = sub - discount;
  const share = sub === 0 ? 0 : total / sub;
  const vat = lines.reduce(
    (sum, line) => sum + vatIncluded(lineTotal(line) * share, line.vatRate ?? "standard"),
    0,
  );
  return { subtotal: sub, discount, vat, total };
}

const PROMO = /^([A-Z]{3,10})(\d{1,2})(?:-MIN(\d+))?$/;

/** Parse codes like `SPRING15` (15% off) or `SAVE10-MIN50` (10% off over £50). */
export function parsePromo(code: string): Result<Discount> {
  const match = PROMO.exec(code.trim().toUpperCase());
  if (!match) return { ok: false, error: `not a promo code: ${code}` };
  const percent = Number(match[2]);
  if (percent === 0) return { ok: false, error: "a promo code must take something off" };
  const minSpend = match[3] === undefined ? undefined : Number(match[3]) * 100;
  return { ok: true, value: { kind: "percent", percent, ...(minSpend ? { minSpend } : {}) } };
}

export function addLine(lines: readonly Line[], line: Line): Line[] {
  const existing = lines.find((l) => l.sku === line.sku);
  if (!existing) return [...lines, line];
  return lines.map((l) =>
    l.sku === line.sku ? { ...l, quantity: l.quantity + line.quantity } : l,
  );
}

export function removeLine(lines: readonly Line[], sku: string, quantity = Infinity): Line[] {
  return lines
    .map((l) => (l.sku === sku ? { ...l, quantity: l.quantity - quantity } : l))
    .filter((l) => l.quantity > 0);
}

export function validateLine(line: Line): Result<Line> {
  if (!/^[A-Z0-9-]{3,20}$/.test(line.sku)) return { ok: false, error: `bad SKU: ${line.sku}` };
  if (!Number.isInteger(line.price) || line.price < 0) {
    return { ok: false, error: `price must be whole pence: ${line.price}` };
  }
  if (!Number.isInteger(line.quantity) || line.quantity < 1) {
    return { ok: false, error: `quantity must be at least 1: ${line.quantity}` };
  }
  return { ok: true, value: line };
}
