# Architecture

Shared libraries live in `libs/`, deployable apps in `apps/`, and the Pulumi
program that packages the Lambda apps in `infra/`.

Apps share code only through `libs/`: no project's workspace manifest may
depend on an app, except a part of its own app group. hk's
`project_boundaries` step checks this before each commit and in CI's lint
job, from mise's project graph (`mise tasks graph`), for pnpm, uv, Cargo and
Go alike.

`apps/shop` is an app group: one app made of a Rust API, a TypeScript client
library and a TypeScript UI, each its own project, tested together in one CI
job. See [App groups](CONTRIBUTING.md#app-groups).
