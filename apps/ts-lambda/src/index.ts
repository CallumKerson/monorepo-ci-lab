import { formatMoney, orderTotal, type Order } from "@mono/ts-core";

// infra/pulumi-py deploys this as "index.handler".
export async function handler(event: {
  order: Order;
}): Promise<{ statusCode: number; body: string }> {
  return { statusCode: 200, body: formatMoney(orderTotal(event.order)) };
}
