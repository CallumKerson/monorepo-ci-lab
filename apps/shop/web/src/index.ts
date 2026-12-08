// The shop's UI: renders the API's products with the shared UI kit.
import { type Product, parseProducts, urlFor } from "@mono/shop-client";
import { PriceTag } from "@mono/ts-ui-kit";
import { API_BASE } from "./api.ts";

export function ProductList(products: readonly Product[]): HTMLUListElement {
  const list = document.createElement("ul");
  list.className = "products";
  for (const product of products.toSorted((a, b) => a.pence - b.pence)) {
    const item = document.createElement("li");
    item.dataset.sku = product.sku;
    item.append(PriceTag({ label: product.name, pence: product.pence }));
    list.append(item);
  }
  return list;
}

export async function loadProducts(
  fetcher: (url: string) => Promise<{ json(): Promise<unknown> }> = fetch,
  base: string = API_BASE,
): Promise<HTMLUListElement> {
  const response = await fetcher(urlFor(base, "GET /products"));
  return ProductList(parseProducts(await response.json()));
}
