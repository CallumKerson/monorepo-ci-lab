# Architecture

Shared libraries live in `libs/` and deployable apps in `apps/`.

Every top-level directory in `apps/` is an app, named after its directory,
and gets its own release pull request
([ADR 23](adr/0023-every-top-level-directory-in-apps-is-an-app.md)). An app
group is one app. `libs/` is released only as part of the apps that use it.

The release and deploy tooling share the repository's conventions through
`libs/release-conventions`, which no app depends on
([ADR 39](adr/0039-the-release-and-deploy-tooling-share-a-conventions-library.md)).

Apps share code only through `libs/`: no project's workspace manifest may
depend on an app, except a part of its own app group. hk's
`project_boundaries` step checks this before each commit and in CI's lint
job, from mise's project graph (`mise tasks graph`), for pnpm, uv, Cargo and
Go alike.

`apps/shop` is an app group: one app made of a Rust API, a TypeScript client
library and a TypeScript UI, each its own project, tested together in one CI
job. See [App groups](CONTRIBUTING.md#app-groups).

Deployable apps carry their own infrastructure: the shop's Pulumi program is
its `infra` component, released with it. `environments/` pins the released
version each app runs in each environment, and the deploy bot in `deploy/`
moves those pins through Deploy pull requests
([ADR 25](adr/0025-deploy-released-apps-through-deploy-pull-requests.md)).
