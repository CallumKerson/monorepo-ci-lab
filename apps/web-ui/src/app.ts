import { slugify, type Order } from "@mono/ts-core";
import { OrderSummary, PriceTag } from "@mono/ts-ui-kit";

export function App(orders: readonly Order[]): HTMLElement {
  const root = document.createElement("main");
  root.id = slugify("Order Dashboard");
  root.append(PriceTag({ label: "Orders", pence: orders.length * 100 }));
  for (const order of orders) root.append(OrderSummary({ order }));
  return root;
}
