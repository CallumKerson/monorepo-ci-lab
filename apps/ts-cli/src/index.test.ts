import { expect, it } from "vitest";
import { render, run } from "./index.ts";

it("slugifies each argument", () => {
  expect(run(["Hello World", "Foo Bar"])).toBe("hello-world/foo-bar");
});

it("renders the slug", () => {
  expect(render(["A B"])).toContain("a-b");
});
