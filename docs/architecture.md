# Architecture

Shared libraries live in `libs/`, deployable apps in `apps/`, and the Pulumi
program that packages the Lambda apps in `infra/`.

`apps/shop` is an app group: one app made of a Rust API, a TypeScript client
library and a TypeScript UI, each its own project, tested together in one CI
job. See [App groups](CONTRIBUTING.md#app-groups).
