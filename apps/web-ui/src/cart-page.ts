/** The cart page: the cart table, a promo form and per-line remove buttons. */
import { CartTable } from "@mono/ts-ui-kit";
import type { Store } from "./store.ts";

function promoForm(store: Store): HTMLFormElement {
  const form = document.createElement("form");
  form.className = "promo";
  const input = document.createElement("input");
  input.name = "code";
  input.placeholder = "Promo code";
  const button = document.createElement("button");
  button.type = "submit";
  button.textContent = "Apply";
  form.append(input, button);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    store.dispatch({ type: "promo", code: input.value });
  });
  const error = store.get().promoError;
  if (error !== undefined) {
    const message = document.createElement("p");
    message.className = "error";
    message.textContent = error;
    form.append(message);
  }
  return form;
}

function removeButtons(store: Store): HTMLElement {
  const list = document.createElement("ul");
  for (const line of store.get().lines) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.textContent = `Remove one ${line.sku}`;
    button.dataset["sku"] = line.sku;
    button.addEventListener("click", () =>
      store.dispatch({ type: "remove", sku: line.sku, quantity: 1 }),
    );
    item.append(button);
    list.append(item);
  }
  return list;
}

function render(root: HTMLElement, store: Store): void {
  const { lines, discounts } = store.get();
  if (lines.length === 0) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Your cart is empty.";
    root.replaceChildren(empty);
    return;
  }
  root.replaceChildren(CartTable({ lines, discounts }), removeButtons(store), promoForm(store));
}

/** Mount the page; it re-renders on every store change. Returns an unmount function. */
export function mountCartPage(root: HTMLElement, store: Store): () => void {
  render(root, store);
  return store.subscribe(() => render(root, store));
}
