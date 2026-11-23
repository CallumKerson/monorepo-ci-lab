import pc from "picocolors";
import { slugify } from "@mono/ts-core";

export function run(args: readonly string[]): string {
  return args.map(slugify).join("/");
}

export function render(args: readonly string[]): string {
  return pc.green(run(args));
}
