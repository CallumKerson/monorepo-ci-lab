import {
  type Discount,
  formatMoney,
  type Line,
  lineTotal,
  orderTotal,
  type Order,
  totals,
} from "@mono/ts-core";

export interface PriceTagProps {
  label: string;
  pence: number;
}

export function PriceTag({ label, pence }: PriceTagProps): HTMLElement {
  const el = document.createElement("span");
  el.className = "price-tag";
  el.textContent = `${label}: ${formatMoney(pence)}`;
  return el;
}

export interface OrderSummaryProps {
  order: Order;
}

export function OrderSummary({ order }: OrderSummaryProps): HTMLElement {
  const el = document.createElement("section");
  el.append(PriceTag({ label: `Order ${order.id}`, pence: orderTotal(order) }));
  return el;
}

export interface CartTableProps {
  lines: readonly Line[];
  discounts?: readonly Discount[];
}

/** A cart as a table, with a footer row per total. */
export function CartTable({ lines, discounts = [] }: CartTableProps): HTMLTableElement {
  const table = document.createElement("table");
  table.className = "cart";
  const body = table.createTBody();
  for (const line of lines) {
    const row = body.insertRow();
    row.dataset["sku"] = line.sku;
    for (const text of [line.sku, String(line.quantity), formatMoney(lineTotal(line))]) {
      row.insertCell().textContent = text;
    }
  }
  const sums = totals(lines, discounts);
  const foot = table.createTFoot();
  const rows: [string, string][] = [
    ["Subtotal", formatMoney(sums.subtotal)],
    ...(sums.discount > 0
      ? [["Discount", `-${formatMoney(sums.discount)}`] as [string, string]]
      : []),
    ["Total", formatMoney(sums.total)],
    ["Includes VAT", formatMoney(sums.vat)],
  ];
  for (const [label, amount] of rows) {
    const row = foot.insertRow();
    row.insertCell().textContent = label;
    row.insertCell().textContent = amount;
  }
  return table;
}
