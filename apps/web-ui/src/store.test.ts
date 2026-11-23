import { describe, expect, it, vi } from "vitest";
import { createStore, EMPTY, load, reduce, save } from "./store.ts";

const tea = { sku: "TEA-1", price: 350, quantity: 1 };

describe("reduce", () => {
  it("adds, merges and removes lines", () => {
    let state = reduce(EMPTY, { type: "add", line: tea });
    state = reduce(state, { type: "add", line: tea });
    expect(state.lines).toEqual([{ ...tea, quantity: 2 }]);
    state = reduce(state, { type: "remove", sku: "TEA-1", quantity: 1 });
    expect(state.lines).toEqual([tea]);
    expect(reduce(state, { type: "clear" })).toBe(EMPTY);
  });

  it("keeps a promo error until a good code arrives", () => {
    const bad = reduce(EMPTY, { type: "promo", code: "nope" });
    expect(bad.promoError).toBe("not a promo code: nope");
    const good = reduce(bad, { type: "promo", code: "SAVE10" });
    expect(good).toMatchObject({ promoError: undefined, discounts: [{ percent: 10 }] });
  });
});

describe("createStore", () => {
  it("notifies subscribers until they unsubscribe", () => {
    const store = createStore();
    const listener = vi.fn();
    const unsubscribe = store.subscribe(listener);
    store.dispatch({ type: "add", line: tea });
    unsubscribe();
    store.dispatch({ type: "add", line: tea });
    expect(listener).toHaveBeenCalledTimes(1);
    expect(store.get().lines[0]?.quantity).toBe(2);
  });
});

describe("persistence", () => {
  it("round-trips lines", () => {
    const data = new Map<string, string>();
    const storage = {
      setItem: (k: string, v: string) => void data.set(k, v),
      getItem: (k: string) => data.get(k) ?? null,
    };
    save(storage, { ...EMPTY, lines: [tea] });
    expect(load(storage).lines).toEqual([tea]);
  });

  it.each(["{", '{"a":1}', '[1, {"sku": 2}]'])("ignores %s", (raw) => {
    expect(load({ getItem: () => raw }).lines).toEqual([]);
  });
});
