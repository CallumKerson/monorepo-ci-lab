/** A small observable store for the cart page: state in, events out. */
import { addLine, type Discount, type Line, parsePromo, removeLine } from "@mono/ts-core";

export interface CartState {
  lines: Line[];
  discounts: Discount[];
  promoError: string | undefined;
}

export type CartEvent =
  | { type: "add"; line: Line }
  | { type: "remove"; sku: string; quantity?: number }
  | { type: "promo"; code: string }
  | { type: "clear" };

export const EMPTY: CartState = { lines: [], discounts: [], promoError: undefined };

export function reduce(state: CartState, event: CartEvent): CartState {
  switch (event.type) {
    case "add":
      return { ...state, lines: addLine(state.lines, event.line) };
    case "remove":
      return { ...state, lines: removeLine(state.lines, event.sku, event.quantity) };
    case "promo": {
      const parsed = parsePromo(event.code);
      return parsed.ok
        ? { ...state, discounts: [parsed.value], promoError: undefined }
        : { ...state, promoError: parsed.error };
    }
    default:
      return EMPTY;
  }
}

export interface Store {
  get(): CartState;
  dispatch(event: CartEvent): void;
  subscribe(listener: (state: CartState) => void): () => void;
}

export function createStore(initial: CartState = EMPTY): Store {
  let state = initial;
  const listeners = new Set<(state: CartState) => void>();
  return {
    get: () => state,
    dispatch(event) {
      const next = reduce(state, event);
      if (next === state) return;
      state = next;
      for (const listener of listeners) listener(state);
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}

/** Persist the cart in storage, ignoring anything that is not a cart. */
export function save(storage: Pick<Storage, "setItem">, state: CartState): void {
  storage.setItem("cart", JSON.stringify(state.lines));
}

function isLine(value: unknown): value is Line {
  return (
    typeof value === "object" &&
    value !== null &&
    "sku" in value &&
    typeof value.sku === "string" &&
    "price" in value &&
    typeof value.price === "number" &&
    "quantity" in value &&
    typeof value.quantity === "number"
  );
}

export function load(storage: Pick<Storage, "getItem">): CartState {
  try {
    const parsed: unknown = JSON.parse(storage.getItem("cart") ?? "[]");
    return Array.isArray(parsed) ? { ...EMPTY, lines: parsed.filter(isLine) } : EMPTY;
  } catch {
    return EMPTY;
  }
}
