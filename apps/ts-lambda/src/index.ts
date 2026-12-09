import { formatMoney, orderTotal, type Order } from "@mono/ts-core";

export async function handler(event: {
  order: Order;
}): Promise<{ statusCode: number; body: string }> {
  return { statusCode: 200, body: formatMoney(orderTotal(event.order)) };
}
