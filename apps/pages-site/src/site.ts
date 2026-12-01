import { type Discount, type Line, slugify } from "@mono/ts-core";
import { CartTable } from "@mono/ts-ui-kit";

export const REPOSITORY = "https://github.com/CallumKerson/monorepo-ci-lab";

/** A sample cart, priced by ts-core and drawn by ts-ui-kit. */
export const SAMPLE_LINES: readonly Line[] = [
  { sku: "mug", price: 800, quantity: 2 },
  { sku: "tea", price: 450, quantity: 3, vatRate: "zero" },
];
export const SAMPLE_DISCOUNTS: readonly Discount[] = [{ kind: "percent", percent: 10 }];

function element(tag: string, text: string): HTMLElement {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

export function Site(): HTMLElement {
  const root = document.createElement("main");
  root.id = slugify("Monorepo CI lab");
  const link = document.createElement("a");
  link.href = REPOSITORY;
  link.textContent = "the repository";
  const intro = element(
    "p",
    "A polyglot monorepo for working out fast, correct pull request CI with mise. See ",
  );
  intro.append(link, ".");
  root.append(
    element("h1", "Monorepo CI lab"),
    intro,
    element("h2", "A cart from the shared libraries"),
    CartTable({ lines: SAMPLE_LINES, discounts: SAMPLE_DISCOUNTS }),
  );
  return root;
}
