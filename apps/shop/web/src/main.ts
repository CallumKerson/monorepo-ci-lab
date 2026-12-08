import { loadProducts } from "./index.ts";

document.querySelector("#app")?.append(await loadProducts());
