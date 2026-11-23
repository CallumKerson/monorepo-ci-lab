import { expect, it } from "vitest";
import { mountCartPage } from "./cart-page.ts";
import { createStore } from "./store.ts";

function mount() {
  const root = document.createElement("div");
  const store = createStore();
  const unmount = mountCartPage(root, store);
  return { root, store, unmount };
}

it("shows an empty cart", () => {
  expect(mount().root.textContent).toBe("Your cart is empty.");
});

it("re-renders as the cart changes", () => {
  const { root, store } = mount();
  store.dispatch({ type: "add", line: { sku: "MUG-1", price: 800, quantity: 2 } });
  expect(root.querySelector("table.cart")).not.toBeNull();
  root.querySelector<HTMLButtonElement>('button[data-sku="MUG-1"]')?.click();
  expect(store.get().lines[0]?.quantity).toBe(1);
  expect(root.querySelector("tfoot")?.textContent).toContain("£8.00");
});

it("applies a promo code from the form", () => {
  const { root, store } = mount();
  store.dispatch({ type: "add", line: { sku: "MUG-1", price: 1000, quantity: 1 } });
  const form = root.querySelector("form");
  const input = root.querySelector("input");
  if (!form || !input) throw new Error("no promo form");
  input.value = "SAVE10";
  form.dispatchEvent(new Event("submit", { cancelable: true }));
  expect(root.querySelector("tfoot")?.textContent).toContain("Discount-£1.00");
});

it("shows a bad promo code", () => {
  const { root, store } = mount();
  store.dispatch({ type: "add", line: { sku: "MUG-1", price: 1000, quantity: 1 } });
  store.dispatch({ type: "promo", code: "nope" });
  expect(root.querySelector(".error")?.textContent).toBe("not a promo code: nope");
});

it("stops rendering after unmount", () => {
  const { root, store, unmount } = mount();
  unmount();
  store.dispatch({ type: "add", line: { sku: "MUG-1", price: 1, quantity: 1 } });
  expect(root.textContent).toBe("Your cart is empty.");
});
