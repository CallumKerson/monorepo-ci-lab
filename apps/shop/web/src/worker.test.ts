import { describe, expect, it } from "vitest";
import worker from "./worker.ts";

// Stands in for a Worker binding: records each request and answers with the
// binding's name.
function binding(name: string) {
  const requests: Request[] = [];
  return {
    requests,
    fetch: async (request: Request) => {
      requests.push(request);
      return new Response(name);
    },
  };
}

function env() {
  return { SHOP_API: binding("api"), ASSETS: binding("assets") };
}

describe("web worker", () => {
  it("forwards /api/* to the API Worker without the prefix", async () => {
    const bindings = env();
    const response = await worker.fetch(
      new Request("https://shop.example/api/products/TEA-01?fields=all", {
        headers: { accept: "application/json" },
      }),
      bindings,
    );
    expect(await response.text()).toBe("api");
    const [forwarded] = bindings.SHOP_API.requests;
    expect(forwarded.url).toBe("https://shop.example/products/TEA-01?fields=all");
    expect(forwarded.headers.get("accept")).toBe("application/json");
    expect(bindings.ASSETS.requests).toHaveLength(0);
  });

  it("serves everything else from the site's static assets", async () => {
    const bindings = env();
    for (const url of ["https://shop.example/", "https://shop.example/apiary.html"]) {
      expect(await (await worker.fetch(new Request(url), bindings)).text()).toBe("assets");
    }
    expect(bindings.ASSETS.requests.map((r) => r.url)).toEqual([
      "https://shop.example/",
      "https://shop.example/apiary.html",
    ]);
    expect(bindings.SHOP_API.requests).toHaveLength(0);
  });
});
