import { formatMoney, orderTotal, type Order } from "@mono/ts-core";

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
