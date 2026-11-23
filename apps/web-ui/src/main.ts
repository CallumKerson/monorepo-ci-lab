import { App } from "./app.ts";

document
  .querySelector("#app")
  ?.append(App([{ id: "1", items: [{ sku: "a", price: 999, quantity: 1 }] }]));
