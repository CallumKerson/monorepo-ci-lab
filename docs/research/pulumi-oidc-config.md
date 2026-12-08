# Pulumi OIDC policies, external stack configs and pre-made Workers

Research for #223, a child of the deployment map #220. It checks three
facts the Pulumi side of the design rests on: whether one Pulumi Cloud
issuer policy can cover every deployment environment, whether per-stack
secrets work with the stack config kept in `environments/`, and whether
Pulumi can manage a Worker's versions and deployments when the setup
command, not Pulumi, created the Worker.

Sources:

- Pulumi Cloud docs on [OIDC issuers (concepts)][oidc-concepts],
  [OIDC issuers (how-to)][oidc-howto], [GitHub as an issuer][oidc-github],
  [secrets][secrets], [drift][drift], [update conflicts][conflicts] and
  the [REST API stack updates reference][rest-updates].
- GitHub's [OIDC reference][gh-oidc] for the `sub` claim.
- The pulumi/pulumi source at tag `v3.279.0` (commit
  [`ccd1f29`](https://github.com/pulumi/pulumi/tree/ccd1f29bef33f36070b80df94b568eb8535d6272)),
  shortened below as `PULUMI/`.
- pulumi-cloudflare `v6.25.0` (6 December 2026) bridges
  cloudflare/terraform-provider-cloudflare; its `upstream` submodule is
  pinned to `v5.30.0` (commit
  [`870748f`](https://github.com/cloudflare/terraform-provider-cloudflare/tree/870748f1ba76d4acdf3e3d4024f55d53dc90d79c)),
  shortened below as `CF/`. Resource behaviour is in that Go code, so
  the Pulumi resources behave the same way.
- Cloudflare docs on [Workers infrastructure as code][cf-iac] and
  [Workers roles and permissions][cf-roles].

`PULUMI` = `https://github.com/pulumi/pulumi/blob/ccd1f29bef33f36070b80df94b568eb8535d6272`
`CF` = `https://github.com/cloudflare/terraform-provider-cloudflare/blob/870748f1ba76d4acdf3e3d4024f55d53dc90d79c`

Anything marked "checked" was run locally with Pulumi CLI 3.279.0, a
`file://` backend and the passphrase secrets provider, using a YAML
program in `apps/shop/infra` and configs in `environments/<environment>/shop/`.
Nothing was run against Pulumi Cloud or Cloudflare.

## Short answers

1. **One rule covers them all, but with this repo's immutable subject
   prefix.** Pulumi policy claim values take wildcards (`*` is zero or
   more characters), so one allow rule with
   `sub = repo:CallumKerson@12272439/monorepo-ci-lab@1469419826:environment:*`
   matches every GitHub environment, preview ones included. The repo uses
   GitHub's immutable subject claims (`use_immutable_subject: true`), so
   the map's `repo:CallumKerson/monorepo-ci-lab:environment:*` would
   match nothing. Personal tokens are listed for "All editions", so the
   individual plan can issue them; whether its UI shows the issuer page
   today couldn't be checked without logging in.
2. **Yes for Pulumi Cloud, by construction; checked for passphrase.**
   The Pulumi Cloud secrets provider keeps nothing in the config file: it
   encrypts and decrypts through the service with a per-stack key, named
   by org, project and stack. Where the file lives doesn't matter. With
   the passphrase provider, `config set --secret`, `config get`,
   `preview` and `up` all work with `--config-file` pointing into
   `environments/`. Three traps apply to both providers: `stack init`
   doesn't take `--config-file`, a relative `--config-file` is resolved
   after `--cwd`, and a missing file is read as empty config without an
   error.
3. **The provider allows it, and Pulumi shouldn't adopt the Worker.**
   `WorkerVersion.workerId` ("ID or name"), `WorkersDeployment.scriptName`
   and `WorkersScriptSubdomain.scriptName` are plain strings with no link
   to a `Worker` resource. Cloudflare's own docs say Terraform can manage
   any subset of the three layers. Per-Worker Editor can't create or
   delete Workers, so owning the `Worker` in Pulumi would make `destroy`
   or a replacement fail with the deploy token. `pulumi preview` needs no
   Cloudflare writes: none of the three resources calls the API while
   planning. It does take the Pulumi Cloud stack lease, so a preview and
   a deploy of the same stack can't run at once.

## 1. Pulumi Cloud OIDC issuer policies

### One rule for every environment

- Each allow policy names a token type and a set of claim rules. "Claim
  values and team scopes support wildcards": `*` matches zero or more
  characters, `?` zero or one, and `.` exactly one
  ([concepts][oidc-concepts], [how-to][oidc-howto]). So a literal `.` in
  a rule is itself a wildcard. The rule below has none.

- Pulumi denies any exchange that no allow policy matches, a new issuer
  starts with no allow policies, deny beats allow, and "policy order and
  how specific each rule is have no effect" ([concepts][oidc-concepts]).

- Pulumi's GitHub guide sets `aud` to `urn:pulumi:org:<org-name>` and
  `sub` to `<sub-claim-prefix>:*`, and finds the prefix with
  `gh api repos/<owner>/<repo>/actions/oidc/customization/sub --jq .sub_claim_prefix`
  ([GitHub guide][oidc-github]). For an individual account the org name
  is the Pulumi username.

- GitHub puts the environment in `sub` whenever the job references one:
  `repo:ORG/REPO:environment:NAME`. The `pull_request` and `ref:` forms
  apply only when the job has no environment ([GitHub OIDC][gh-oidc]).

- Repositories created after 15 July 2026 use immutable subject claims,
  `repo:OWNER@OWNER-ID/REPO@REPO-ID:...` ([GitHub OIDC][gh-oidc]). This
  repo does. Checked with the API:

  ```json
  {"use_default":true,"use_immutable_subject":true,
   "sub_claim_prefix":"repo:CallumKerson@12272439/monorepo-ci-lab@1469419826"}
  ```

GitHub's page shows the immutable form only with a `ref:` suffix; that
the environment suffix follows the same prefix is inferred from the
prefix being shared, not checked; the first deploy run will confirm it.
So the one allow rule is:

| Field      | Value                                                                    |
| ---------- | ------------------------------------------------------------------------ |
| Token type | Personal, scope `user:<pulumi-username>`                                 |
| `aud`      | `urn:pulumi:org:<pulumi-username>`                                       |
| `sub`      | `repo:CallumKerson@12272439/monorepo-ci-lab@1469419826:environment:*`    |

It matches `shop-staging`, `shop-staging-preview`, `pages-site-production`
and every later deployment, so adding a deployment needs no Pulumi change.
Writing one rule per environment would work too, but gains nothing: every
rule issues the same personal token (below).

Consequences:

- **Every job that logs in to Pulumi must reference a GitHub
  environment**, including the daily drift check. A job without one gets
  `sub = ...:ref:refs/heads/main` (or `:pull_request`), which the rule
  doesn't match.
- **The policy can't make preview weaker than deploy.** A personal token
  acts as "the named user, with that user's permissions"
  ([concepts][oidc-concepts]), whichever environment asked for it. The
  only lever is the rule set: drop `-preview` environments from it and
  previews get no Pulumi token at all, which breaks preview. So, as the
  map says, separation rests on the GitHub environments and the
  Cloudflare child tokens; a preview job holds a Pulumi token that could
  change state, but only a read-only Cloudflare token.
- OIDC-issued tokens "don't receive admin privileges unless the exchange
  explicitly requests the admin scope" ([concepts][oidc-concepts]).
  Stack reads, previews and updates don't need admin.

### Personal tokens on an individual account

- Token types by edition: Personal, "All editions"; Organization,
  Essentials, Pro and Enterprise; Team, Pro and Enterprise; Deployment
  runner, Enterprise ([concepts][oidc-concepts]). The GitHub guide says
  the same: "Personal tokens are available on all Pulumi editions"
  ([GitHub guide][oidc-github]).
- `pulumi/auth-actions` asks for one with
  `requested-token-type: urn:pulumi:token-type:access_token:personal` and
  `scope: user:<pulumi-username>` ([GitHub guide][oidc-github]).
- Not checked: whether the individual plan's UI shows **Settings → Access
  Management → OIDC Issuers** today. A Pulumi community thread from
  November 2025 (low trust, not a primary source) reported the page
  missing from individual accounts, with the API still working, and a
  Pulumi staff reply that it would come back. If the page is missing,
  the issuer and policy can be created through the REST API instead.

## 2. Stack config outside the program directory

### Pulumi Cloud secrets provider

The file's location can't affect it, because the file holds no key
material:

- With no `secretsprovider` and no `encryptionsalt` in the stack config,
  the CLI uses the backend's default secrets manager
  (`PULUMI/pkg/cmd/pulumi/stack/secrets.go`, `GetSecretsManager`). For
  Pulumi Cloud that is the service manager, built from the stack's
  identity (owner, project, stack). It clears `encryptionsalt`,
  `secretsprovider` and `encryptedkey` from the config it was given
  (`PULUMI/pkg/secrets/service/manager.go#L162-L197`).
- Encrypting and decrypting are service calls keyed by that stack:
  `c.client.EncryptValue(ctx, c.stack, ...)` and
  `c.client.DecryptValue(ctx, c.stack, ...)`
  (`PULUMI/pkg/secrets/service/manager.go#L64-L102`).
- Pulumi Cloud "automatically manages per-stack encryption keys", and
  only users with read access to the stack can get them
  ([secrets][secrets]).
- With `--config-file`, the CLI loads and saves exactly that path
  (`PULUMI/pkg/cmd/pulumi/stack/io.go#L52-L90`).

So `pulumi config set --secret --stack staging --config-file environments/staging/shop/Pulumi.staging.yaml`
writes a `secure:` value that only the `staging` stack's key can read,
and `preview` and `up` decrypt it with the same flags. Ciphertext copied
into another environment's file won't decrypt under that stack. This is
from the source, not a run: I didn't log in to Pulumi Cloud.

### Passphrase provider (checked)

| Step                                                                                    | Result                                                  |
| --------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| `stack init staging --secrets-provider passphrase`, then move `Pulumi.staging.yaml` out | Works; the file holds only `encryptionsalt`             |
| `config set --secret token ... --config-file <external>`                                | Writes `secure:` into the external file only            |
| `config get`, `config --show-secrets`, `up`, `stack output --show-secrets`              | Decrypt correctly                                       |
| Wrong `PULUMI_CONFIG_PASSPHRASE`                                                        | `error: ... incorrect passphrase`                       |
| `config set --secret` into a new external file, without moving the init file            | Writes a second, new salt; `up` records it in the state |
| Staging's file read as the production stack (same passphrase)                           | Decrypts: passphrase ciphertext isn't tied to a stack   |

The last two rows are passphrase-only: salt and ciphertext live in the
file, not with the stack. They don't apply to Pulumi Cloud.

### Traps for both providers (checked)

- **`stack init` has no `--config-file`** ("unknown flag"). It writes
  `Pulumi.<stack>.yaml` next to the program. With Pulumi Cloud that file
  holds nothing useful, so the setup command can delete it; with a
  passphrase provider it must be moved.
- **A relative `--config-file` is resolved after `--cwd`/`-C`.** From the
  repo root, `pulumi -C apps/shop/infra --config-file environments/staging/shop/Pulumi.staging.yaml`
  reads nothing; `../../../environments/...` works. The
  `pulumi:preview` and `pulumi:deploy` templates should pass an absolute
  path, for example from `$MISE_PROJECT_ROOT`.
- **A missing file is empty config, not an error.** `pulumi config
  --config-file /nope/x.yaml` lists nothing and exits 0. `preview` and
  `up` fail only if the project declares a config key without a default
  ("missing configuration value") or if the CLI must save the file (with
  a passphrase provider it tries to write a new salt). The
  `custom:environments` test task, which already validates each
  directory, should check that `Pulumi.<environment>.yaml` exists, and
  the program should declare its required keys in `Pulumi.yaml` so
  Pulumi validates them.

## 3. Pre-made Workers and `pulumi preview`

### Managing versions and deployments without the `Worker` resource

- `WorkerVersion` needs only `accountId` and `workerId`, "Identifier for
  the Worker, which can be ID or name"
  (`CF/docs/resources/worker_version.md`). It calls
  `POST /workers/workers/{worker_id}/versions` with that string
  (`CF/internal/services/worker_version/resource.go#L143`).
- `WorkersDeployment` needs `accountId`, `scriptName`, `strategy` and
  `versions`, and calls `/workers/scripts/{script_name}/deployments`
  (`CF/internal/services/workers_deployment/resource.go#L82`).
  `WorkersScriptSubdomain` needs `accountId`, `scriptName` and `enabled`.
- Neither resource has a dependency on a `Worker` resource. In
  Cloudflare's example, `cloudflare_worker_version` uses
  `worker_id = cloudflare_worker.my_worker.id` and the deployment uses
  `script_name = cloudflare_worker.my_worker.name`, and the docs say you
  can manage "just the `cloudflare_worker` resource" and leave versions
  or deployments to other tools ([Cloudflare IaC][cf-iac]). The reverse,
  versions and deployments without the Worker, works the same way: pass
  the Worker's name.
- `WorkersScriptSubdomain` "is redundant with `cloudflare_worker` and
  should not be used together"; with a `Worker` resource you'd use its
  `subdomain` attribute instead
  (`CF/docs/resources/workers_script_subdomain.md`). Not managing the
  `Worker` makes `WorkersScriptSubdomain` the right resource. The setup
  command should leave subdomain settings unset, so only Pulumi owns
  them.

Lifecycle details that follow from the code:

- `WorkerVersion` and `WorkersDeployment` have empty `Delete` methods
  (`CF/internal/services/worker_version/resource.go#L421`,
  `CF/internal/services/workers_deployment/resource.go#L150`), and
  `WorkersDeployment` has no update ("Update is not supported"), so
  every change replaces it. Each deploy leaves the old version and
  deployment in place in Cloudflare, which keeps rollback possible.
  Deployments can use only the last 100 uploaded versions.
- Version fields are immutable (`RequiresReplace`), matching Cloudflare's
  "Worker versions are immutable at the API level" ([Cloudflare IaC][cf-iac]).

### Why not import or adopt the Worker

- Per-Worker Editor "reads, updates, deploys, and renames existing
  Workers" but "cannot create or delete Workers", and per-Worker access
  can't be granted to a Worker that doesn't exist yet ([Cloudflare
  roles][cf-roles]). That is why setup creates the Workers.
- If Pulumi imported the `Worker`, a `destroy` or any replacement would
  call `DELETE /workers/workers/{id}`
  (`CF/internal/services/worker/resource.go#L215`) and fail with the
  deploy token. Avoiding that needs `retainOnDelete` and `protect`,
  plus an import step in setup, for little gain.
- What Pulumi would gain is the Worker-level settings (`logpush`,
  `observability`, `tags`, `subdomain`). Version settings (bindings,
  compatibility date, assets, placement) are already on
  `WorkerVersion`. If Worker-level settings are wanted later, adopting
  with `import` plus `retainOnDelete: true` is the path; the first slice
  doesn't need them.

### Does `pulumi preview` need write access?

Cloudflare: no.

- `pulumi preview` without `--refresh` doesn't call provider `Read`, and
  the three resources' `ModifyPlan` methods are empty, so planning makes
  no Cloudflare calls (`CF/internal/services/*/resource.go`, `ModifyPlan`).
- With `--refresh`, reads use `GET` on versions (with modules),
  deployments and the subdomain. Each resource's docs list
  "Individual Workers Content Read-Only" among accepted permissions
  (`CF/docs/resources/worker_version.md`,
  `workers_deployment.md`, `workers_script_subdomain.md`). Version reads
  include the code, which is why Content, not Metadata, Read-Only is
  needed.

Pulumi Cloud: a preview is an update with a lease.

- The REST API starts a preview as an update of kind `preview`;
  starting one returns a lease token, and returns "409 if another update
  is already in progress on the stack" ([REST stack updates][rest-updates]).
  "Only one lease can be active per stack" ([update conflicts][conflicts]).
- The CLI does the same for `pulumi preview` on a Pulumi Cloud stack: it
  creates a `preview` update and starts it, turning a 409 into a
  conflicting-update error
  (`PULUMI/pkg/backend/httpstate/client/client.go#L1597`,
  `PULUMI/pkg/backend/httpstate/backend.go#L1957-L1961`).
- So the preview job needs a Pulumi token that can update the stack (the
  personal token can), and a preview that overlaps a deploy, or the
  drift check, fails with 409 rather than waiting.
- Decrypting the stack's config secrets needs read access to the stack
  ([secrets][secrets]); the personal token has it.
- Not checked: whether the provider's `Configure` validates the token
  with an account-wide call that a per-Worker token would fail. The
  code paths above suggest it doesn't, but nothing was run against
  Cloudflare.

### Drift check

`pulumi preview --expect-no-changes` compares the program with the state,
not with Cloudflare, unless `--refresh` is given, so it misses changes
made outside Pulumi. Pulumi's drift guide calls
`pulumi refresh --preview-only` "the canonical way to detect drift from
the CLI": it "does not modify the state file and does not change any
cloud resources", and with `--expect-no-changes` it exits non-zero on
drift ([drift][drift]). `pulumi preview --refresh --expect-no-changes` also
reads the cloud first. Either works with the read-only child token.

## What this means for the design (#220)

Nothing in the agreed design has to change. Details to carry into the
spec:

1. Write the issuer rule as
   `repo:CallumKerson@12272439/monorepo-ci-lab@1469419826:environment:*`,
   not `repo:CallumKerson/monorepo-ci-lab:environment:*`, and have the
   setup command read the prefix from the API instead of hard-coding it.
2. Every Pulumi job references a GitHub environment, the drift check
   included (`<app>-<environment>-preview`).
3. The setup command runs `pulumi stack init` without `--config-file`,
   then deletes (Pulumi Cloud) the `Pulumi.<environment>.yaml` it leaves
   next to the program.
4. The `pulumi:*` templates pass an absolute `--config-file`, and the
   `custom:environments` test checks that each deployment's
   `Pulumi.<environment>.yaml` exists.
5. Put preview, deploy and drift for one deployment in the same
   concurrency group (`deploy-<app>-<environment>`, without
   `cancel-in-progress`), since all three take the stack lease.
6. The drift check runs `pulumi refresh --preview-only --expect-no-changes`
   (or `preview --refresh --expect-no-changes`), not plain `preview`.
7. Pulumi doesn't manage the `Worker`; it uses `WorkerVersion`,
   `WorkersDeployment` and `WorkersScriptSubdomain` with the Worker's
   name, and setup leaves the subdomain setting alone.

[oidc-concepts]: https://www.pulumi.com/docs/administration/concepts/oidc-issuers/
[oidc-howto]: https://www.pulumi.com/docs/administration/access-identity/oidc-issuers/
[oidc-github]: https://www.pulumi.com/docs/administration/access-identity/oidc-issuers/github/
[secrets]: https://www.pulumi.com/docs/iac/concepts/secrets/
[drift]: https://www.pulumi.com/docs/iac/operations/stack-management/drift/
[conflicts]: https://www.pulumi.com/docs/iac/operations/troubleshooting/update-conflicts/
[rest-updates]: https://www.pulumi.com/docs/reference/cloud-rest-api/stack-updates/
[gh-oidc]: https://docs.github.com/en/actions/reference/security/oidc
[cf-iac]: https://developers.cloudflare.com/workers/platform/infrastructure-as-code/
[cf-roles]: https://developers.cloudflare.com/workers/authorization/workers/
