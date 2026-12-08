# fnox Cloudflare leases in CI

Research for #222, a child of the deployment map #220. It checks three
facts the credential design rests on: how a Cloudflare lease's child
token reaches the command, how a task picks a preview or deploy child,
and how revocation and fnox's CI settings behave on a runner.

Sources are the fnox docs at <https://fnox.jdx.dev> and the jdx/fnox
source at tag `v1.52.0` (commit
[`694d729`](https://github.com/jdx/fnox/tree/694d7295b92956a8b6771fdbab050b38e555cf4a)).
Source links below are pinned to that commit, shortened as `SRC/`. The
behaviour marked "checked" was also run locally with fnox 1.51.0, using a
stand-in `command` lease and no Cloudflare credentials.

`SRC` = `https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a`

## Short answers

1. **Yes, and yes.** The Cloudflare backend reads its parent from the
   process environment (`CLOUDFLARE_API_TOKEN`, then `CF_API_TOKEN`), and
   `fnox exec` sets the child under the same name, which overrides the
   inherited value. The command never sees the parent. Checked.
2. **Profiles work, but this design doesn't need them.** A profile's
   `[profiles.<name>.leases.<lease>]` replaces the top-level lease of the
   same name. But a Cloudflare lease with no `policies` copies the
   parent's policies (minus API Tokens permissions), and each GitHub
   environment already holds a parent scoped to that deployment. So one
   lease with no policies gives a read-only child in the preview
   environment and an editor child in the deploy environment, with no
   profile and no Worker names in `fnox.toml`.
3. **Mostly, with three traps.** `fnox lease revoke --all` deletes every
   active child in the ledger for that project directory, and on a
   GitHub-hosted runner that ledger holds only this job's leases. But it
   needs the parent token in its environment, the same profile and the
   same project directory as the `fnox exec` calls, and it exits 0 even
   when Cloudflare deletion fails or the lease config isn't found.
   `FNOX_NON_INTERACTIVE=true` behaves as expected. `FNOX_IF_MISSING=error`
   applies to secrets, not leases: a missing parent makes fnox skip the
   lease with a warning and run the command anyway, unless the parent is
   also declared as a secret.

## 1. The child replaces the parent

### How the parent is read

The Cloudflare backend takes the parent straight from the process
environment, `CLOUDFLARE_API_TOKEN` first, then `CF_API_TOKEN`, both when
checking prerequisites and when creating or deleting a child
([`SRC/crates/fnox-core/src/lease_backends/cloudflare.rs#L13-L24`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease_backends/cloudflare.rs#L13-L24),
[`#L98-L107`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease_backends/cloudflare.rs#L98-L107)).
The docs say the same: "fnox reads the parent token from
`CLOUDFLARE_API_TOKEN`, then `CF_API_TOKEN`. Store it as a secret with
one of those names [...] or export it"
([Cloudflare lease, Bootstrap credentials](https://fnox.jdx.dev/leases/cloudflare.html#bootstrap-credentials)).
A GitHub environment secret exposed as `CLOUDFLARE_API_TOKEN` in the
step's `env` is an exported variable, so it works as the parent.

### How the child reaches the command

The child is returned under `env_var`, which defaults to
`CLOUDFLARE_API_TOKEN`
([`cloudflare.rs#L330-L447`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease_backends/cloudflare.rs#L330-L447);
[Configuration table](https://fnox.jdx.dev/leases/cloudflare.html#configuration)).
`fnox exec` builds the command's environment in `assemble`: "A lease
credential beats a same-name secret", and lease credentials with no
matching secret are added to the variables to set
([`SRC/src/child_env.rs#L353-L445`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/src/child_env.rs#L353-L445)).
`exec` then calls `cmd.env(key, value)` for each, which overrides the
inherited value
([`SRC/src/commands/exec.rs#L199-L210`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/src/commands/exec.rs#L199-L210)).
The docs: "The command sees the child token in `CLOUDFLARE_API_TOKEN`;
the parent token stays out of its environment"
([Quick start](https://fnox.jdx.dev/leases/cloudflare.html#quick-start)).

Checked: with `CLOUDFLARE_API_TOKEN=parent` in the environment and a
stand-in lease that returns `child-$CLOUDFLARE_API_TOKEN`, the command
printed `child-parent`.

### Other things that follow

- **`fnox exec` doesn't revoke on exit.** Nothing in `exec` revokes; the
  child lives until it expires or is revoked
  ([`exec.rs`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/src/commands/exec.rs)).
  `--replace` is refused when the profile has leases.
- **Leases are cached and reused** until 5 minutes before expiry, or
  until the lease's config changes
  ([How caching works](https://fnox.jdx.dev/guide/leases.html#how-caching-works);
  `LEASE_REUSE_BUFFER_SECS = 300` in
  [`SRC/crates/fnox-core/src/lease.rs#L14-L15`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease.rs#L14-L15)).
  So `deploy` then `smoke` in one job share one child. With a 30-minute
  lease, a later `fnox exec` in the same job can be handed a child with
  as little as 5 minutes left. Keep each task to one `fnox exec`, and make
  the duration cover the longest job, not just the longest task.
- **With no encryption provider, the child is cached in plain text** in
  the ledger
  ([`lease.rs#L574-L620`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease.rs#L574-L620)).
  Harmless on an ephemeral runner; on a self-hosted one, revoke at the end
  of the job.
- **The parent needs API Tokens: Edit** plus every permission the child
  should get. API Tokens permission groups are never passed to the child
  ([Bootstrap credentials](https://fnox.jdx.dev/leases/cloudflare.html#bootstrap-credentials);
  `fetch_parent_policies`,
  [`cloudflare.rs#L233-L326`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease_backends/cloudflare.rs#L233-L326)).
- **Account tokens need a literal `account_id`.** `token_type = "account"`
  requires it, and fnox's Tera templating covers secret defaults and
  provider fields, not lease fields
  ([Templates](https://fnox.jdx.dev/reference/configuration.html)). The
  account ID goes in `fnox.toml` as written.
- Child tokens are named `fnox-lease-fnox-exec-<lease>` in the dashboard.

## 2. Picking a preview or deploy child

### Profiles work

`Config::get_leases` starts from the top-level `[leases]` and extends it
with each active profile's leases, so a profile lease with the same name
replaces the top-level one whole
([`SRC/crates/fnox-core/src/config.rs#L3064-L3078`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/config.rs#L3064-L3078);
[Leases in profiles](https://fnox.jdx.dev/guide/leases.html#leases-in-profiles);
[Profiles reference](https://fnox.jdx.dev/reference/configuration.html#profile-configuration)).
Select the profile with `-P deploy` or `FNOX_PROFILE=deploy`. Checked:
the same `fnox exec` gave the top-level child without a profile and the
profile's child with `-P deploy`.

### Inheritance makes them unnecessary here

Without `policies`, "fnox reads the parent token's policies, drops the API
Tokens permission groups, and gives the child the rest"
([Policies](https://fnox.jdx.dev/leases/cloudflare.html#policies)). The
code verifies the parent, reads its policies (resources included) and
reuses them
([`cloudflare.rs#L233-L326`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease_backends/cloudflare.rs#L233-L326),
[`#L349-L355`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease_backends/cloudflare.rs#L349-L355)).

The map's design (point 7) already gives each deployment two GitHub
environments with different parents: `<app>-<environment>-preview` holds
a read-only parent, `<app>-<environment>` an editor parent, both scoped to
the deployment's Workers by `//deploy:setup`. So the GitHub environment
the job runs in already decides the child's scope, and the child can
never be wider than its parent. One lease with no `policies` serves every
app, environment and task.

Explicit `policies` in profiles would be worse here: per-Worker resource
keys differ for every deployment, so `fnox.toml` would need a profile per
app, environment and task, and a profile mismatch (deploy profile in a
preview job) would only fail at token creation.

### Sketch `fnox.toml` (recommended: inherit)

```toml
# Parent: a GitHub environment secret exported as CLOUDFLARE_API_TOKEN.
# Declared with env = false so FNOX_IF_MISSING=error stops a job whose
# parent is missing, and the parent never reaches the command.
[secrets]
CLOUDFLARE_API_TOKEN = { env = false, description = "Parent token from the GitHub environment" }

# One lease for preview and deploy. No policies: the child copies the
# parent's (minus API Tokens), so the preview environment's read-only
# parent gives a read-only child and the deploy environment's editor
# parent an editor child, both scoped to the deployment's Workers.
[leases.cloudflare]
type = "cloudflare"
token_type = "account"
account_id = "<cloudflare account ID>"
duration = "30m"
```

### Sketch `fnox.toml` (alternative: profiles)

Only if one parent must serve both tasks. The permission group IDs come
from Cloudflare's permission groups API
([Policies](https://fnox.jdx.dev/leases/cloudflare.html#policies)); the
resource key shown is account-wide, and per-Worker scoping would need a
profile per deployment.

```toml
[secrets]
CLOUDFLARE_API_TOKEN = { env = false }

# Default (no profile): the read-only preview child, so forgetting the
# profile never yields write access.
[leases.cloudflare]
type = "cloudflare"
token_type = "account"
account_id = "<cloudflare account ID>"
duration = "30m"

[[leases.cloudflare.policies]]
resources = { "com.cloudflare.api.account.{account_id}" = "*" }
permission_groups = [{ id = "<Workers Scripts Read ID>", name = "Workers Content Read-Only" }]

# fnox exec -P deploy: replaces the whole lease above.
[profiles.deploy.leases.cloudflare]
type = "cloudflare"
token_type = "account"
account_id = "<cloudflare account ID>"
duration = "30m"

[[profiles.deploy.leases.cloudflare.policies]]
resources = { "com.cloudflare.api.account.{account_id}" = "*" }
permission_groups = [{ id = "<Workers Scripts Write ID>", name = "Workers Editor" }]
```

## 3. Revoking and CI settings

### `fnox lease revoke --all`

- **Scope.** The ledger is `$FNOX_STATE_DIR` (default
  `$XDG_STATE_HOME/fnox`, else `~/.local/state/fnox`) `/leases/<hash of
  project dir>.toml`
  ([`SRC/crates/fnox-core/src/env.rs#L67-L78`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/env.rs#L67-L78),
  [`lease.rs#L58-L97`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease.rs#L58-L97)).
  The project directory is the nearest directory above the working
  directory with a config file. `--all` revokes every active,
  unexpired record in that ledger
  ([`SRC/src/commands/lease.rs#L587-L680`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/src/commands/lease.rs#L587-L680);
  [`fnox lease revoke`](https://fnox.jdx.dev/cli/lease/revoke.html)).
  On a GitHub-hosted runner each job starts with an empty home directory,
  so that is exactly the children minted in this job, provided every
  `fnox exec` resolved to the same project directory. A mise task that
  runs in `apps/shop` with only a root `fnox.toml` shares the root's
  ledger; an app-level `fnox.toml` would give it a ledger of its own.
- **It needs the parent.** Deleting a child is `DELETE
  .../tokens/<id>` authenticated with the parent from the environment
  ([`cloudflare.rs#L449-L494`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/lease_backends/cloudflare.rs#L449-L494)).
  The `always()` step must have `CLOUDFLARE_API_TOKEN` set from the same
  GitHub environment secret. A 404 counts as already deleted.
- **It needs the same lease config.** Revocation builds the backend from
  the current profile's lease of the recorded name
  ([`lease.rs#L756-L850`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/src/commands/lease.rs#L756-L850)).
  Run with a profile that lacks it and fnox prints "backend '...' not
  found in config; only the local ledger entry was revoked" and exits 0.
  Checked. With the inherit sketch there is no profile, so this can't
  go wrong.
- **It never fails the step.** A failed Cloudflare call is a warning; the
  ledger entry is still marked revoked and the command exits 0
  ([`lease.rs#L756-L850`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/src/commands/lease.rs#L756-L850)).
  The `always()` step is best effort; the 30-minute expiry is the real
  bound, and stray `fnox-lease-*` tokens show in the dashboard.
- Expired children are left to `fnox lease cleanup`; in CI they have
  already expired at Cloudflare, so nothing is lost.

### `FNOX_NON_INTERACTIVE=true`

Same as `--non-interactive`: fnox never prompts or opens a browser, and a
provider that needs an interactive login fails at once
([Environment variables](https://fnox.jdx.dev/reference/environment.html);
[CI guide](https://fnox.jdx.dev/guide/ci.html)). Leases never prompt under
`fnox exec` anyway: the interactive `fnox lease create -i` is only
suggested in a warning
([`SRC/src/child_env.rs#L509-L545`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/src/child_env.rs#L509-L545)).
It behaves as expected.

### `FNOX_IF_MISSING=error`

It overrides `if_missing` for every **secret**
([Environment variables](https://fnox.jdx.dev/reference/environment.html);
order in
[`SRC/crates/fnox-core/src/settings.rs#L87-L101`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/settings.rs#L87-L101)).
Leases are separate: when a lease's prerequisites are missing and there
is no cached child, `fnox exec` logs "Skipping lease" and runs the command
without it; only a failure after the prerequisites pass is fatal
([`child_env.rs#L509-L560`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/src/child_env.rs#L509-L560)).
Checked: with no parent and `FNOX_IF_MISSING=error`, the command ran with
`CLOUDFLARE_API_TOKEN` unset and fnox exited 0. Pulumi would then fail
with its own auth error, so nothing leaks, but the cause is less clear.

Declaring the parent as a secret, `CLOUDFLARE_API_TOKEN = { env = false }`,
fixes that. A secret with no provider resolves from the environment
variable of its name
([Resolution order](https://fnox.jdx.dev/reference/configuration.html#resolution-order);
[`SRC/crates/fnox-core/src/secret_resolver.rs#L869-L884`](https://github.com/jdx/fnox/blob/694d7295b92956a8b6771fdbab050b38e555cf4a/crates/fnox-core/src/secret_resolver.rs#L869-L884)),
it is resolved before leases run because the lease consumes it, and
`env = false` keeps it out of the command. Checked: with it declared and
no parent, fnox failed with "Secret 'CLOUDFLARE_API_TOKEN' not found" and
didn't run the command; with the parent set, the command still saw only
the child.

## What this means for the design

Nothing in the map's agreed design has to change. Three refinements for
the spec:

1. **No profiles.** One `[leases.cloudflare]` with no `policies`; the
   GitHub environment's parent decides the child's permissions and Worker
   scope. `//deploy:setup` must give each parent API Tokens: Edit on top
   of Workers Content Read-Only (preview) or Workers Editor (deploy),
   scoped to the deployment's Workers. Whether an account token with API
   Tokens: Edit can also delete or create other tokens in the account,
   which would widen what a leaked preview parent can do, is a Cloudflare
   question this research didn't check.
2. **Declare the parent** as `CLOUDFLARE_API_TOKEN = { env = false }` and
   set `FNOX_NON_INTERACTIVE=true` and `FNOX_IF_MISSING=error` on the job,
   so a missing parent stops the job before Pulumi runs.
3. **Revoke as a best-effort `always()` step** in the same working
   directory, with the parent secret in its `env`. Don't rely on its exit
   code. Keep one `fnox exec` per task, and a lease duration that covers
   the whole job, since later calls reuse the cached child.
