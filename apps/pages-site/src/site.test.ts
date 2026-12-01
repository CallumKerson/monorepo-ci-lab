import { expect, it } from "vitest";
import { REPOSITORY, Site } from "./site.ts";

it("renders the sample cart with ts-ui-kit's table", () => {
  const site = Site();
  expect(site.id).toBe("monorepo-ci-lab");
  const rows = site.querySelectorAll<HTMLTableRowElement>("table.cart tbody tr");
  expect([...rows].map((row) => row.dataset["sku"])).toEqual(["mug", "tea"]);
  expect(site.querySelector("tfoot")?.textContent).toContain("Discount");
});

it("links to the repository", () => {
  expect(Site().querySelector("a")?.href).toBe(REPOSITORY);
});
