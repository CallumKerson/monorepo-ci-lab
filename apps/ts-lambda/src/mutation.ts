// MUTATION: evaluates code from the Lambda event (CodeQL js/code-injection).
export async function run(event: { code: string }): Promise<unknown> {
  // oxlint-disable-next-line no-eval
  return eval(event.code);
}
