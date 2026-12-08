# Per-Worker Cloudflare token scoping

Research for [#224](https://github.com/CallumKerson/monorepo-ci-lab/issues/224),
under the map [#220](https://github.com/CallumKerson/monorepo-ci-lab/issues/220).
Read on 2026-12-08, with no Cloudflare account and no credentials, so nothing
here was tested against the live API.

## Summary

1. **Resource key:** a policy scoped to one Worker uses
   `com.cloudflare.edge.worker.script.<worker id>`, nested under the account
   key, with the `Individual Workers …` permission groups, on account-owned
   tokens only. `<worker id>` is the Worker's immutable ID, not its name.
   Cloudflare's own docs don't show the key; it comes from Cloudflare's live
   permission-group catalogue as read by two independent public codebases.
   Treat it as very likely but confirm it from a dashboard-made token (steps
   below).
2. **fnox can't write that key yet.** fnox's explicit lease `policies` take a
   flat string-to-string `resources` map, so the nested shape can't be
   expressed. A lease with no `policies` inherits the parent token's policies
   verbatim (nested resources included, API Tokens groups removed), and that
   path works.
3. **API Tokens reach:** `Account API Tokens Write` is only grantable at
   account scope, and the list, update, delete and roll endpoints take any
   token ID in the account. Nothing documented stops a staging parent from
   listing, editing, deleting or **rolling** production's parent. Rolling
   returns the new secret to the caller, so this is a possible privilege
   escalation, not just denial of service. Unverified either way; assume the
   worst until tested.

## 1. The per-Worker resource key

### What Cloudflare documents

- The [changelog of 2026-09-15](https://developers.cloudflare.com/changelog/post/2026-09-15-granular-worker-permissions/)
  adds four Worker roles (Metadata Read-Only, Content Read-Only, Editor,
  Admin) at platform, product or individual-Worker scope, configurable "in
  the dashboard, through the API, or with Terraform". For CI it says to create
  an account-owned token under Manage Account > Account API Tokens and set the
  scope to "Specified Workers". It gives no API example.
- [Workers roles and permissions](https://developers.cloudflare.com/workers/authorization/)
  says tokens support resource-level permissions, recommends "API token with
  individual Worker" plus Editor for "Automated deployments to one specific
  Worker", and that Wrangler needs an account-owned token for this.
- [Workers authorization](https://developers.cloudflare.com/workers/authorization/workers/):
  "You cannot grant per-Worker access to a Worker that does not exist yet",
  and "Creating new Workers requires product-level `Admin` access". Editor
  "Can read, update, deploy, and rename existing Workers, including script
  content, settings, schedules, versions, deployments, and observability" but
  "Cannot create or delete Workers". Routes and custom domains also need
  `Workers Routes Write` on each affected zone. Editor can put and delete
  secrets on existing Workers.
- [Create tokens via the API](https://developers.cloudflare.com/fundamentals/api/how-to/create-via-api/)
  and the [permissions reference](https://developers.cloudflare.com/fundamentals/api/reference/permissions/)
  still describe only user, account and zone resources
  (`com.cloudflare.api.user`, `com.cloudflare.api.account`,
  `com.cloudflare.api.account.zone`). Neither mentions Workers resources or
  the new role groups.
- The Terraform provider's generated docs list the new groups as accepted
  permissions on Worker endpoints, for example
  [`cloudflare_workers_script`](https://github.com/cloudflare/terraform-provider-cloudflare/blob/870748f1ba76d4acdf3e3d4024f55d53dc90d79c/docs/data-sources/workers_script.md):
  `Individual Workers Admin`, `Individual Workers Content Read-Only`,
  `Individual Workers Editor`, `Individual Workers Metadata Read-Only`. The
  [`cloudflare_account_token`](https://github.com/cloudflare/terraform-provider-cloudflare/blob/main/docs/resources/account_token.md)
  docs show only an account-scoped example; `resources` is a JSON string, so
  nesting is allowed.

### What the live catalogue says (second-hand)

Cloudflare's permission-group catalogue (`GET
/accounts/{account_id}/tokens/permission_groups`) needs a token, so it wasn't
read directly. Two public codebases record what it returns:

- Alchemy's [PR #2458](https://github.com/alchemy-run/alchemy/pull/2458)
  (merged 2026-10-23) synced its catalogue from that endpoint. The new groups
  have scope `com.cloudflare.edge.worker.script`, where account-wide groups
  have `com.cloudflare.api.account`:

  | Group | ID |
  | --- | --- |
  | Individual Workers Admin | `1ef41180fdf74cf7b67415d2708167ac` |
  | Individual Workers Editor | `7e79ec33834341f28dd431ab73884400` |
  | Individual Workers Content Read-Only | `1b68681d11f443a4979c6d08c3211f13` |
  | Individual Workers Metadata Read-Only | `afa629b86102452b8b744a5485b870e1` |
  | Workers Editor (account-wide) | `d7ba8d4dce414197a3efab21b2f87eb8` |
  | Account API Tokens Write | `5bc3f8b21c554832afc660159ab75fa4` |

  The PR's tested observations: the key takes the Worker's ID ("script tag"),
  not its name; a name-keyed token is accepted but gets 403 on the Worker; a
  top-level Worker key returns HTTP 500; user-owned tokens reject these roles
  ("User tokens cannot reference roles with granular resource scopes").

- Thunderbird's [stats provisioning script](https://github.com/thunderbird/stats/blob/a92b701addd17a15d871da04f80e469d1b53aa1e/deploy/provision_cloudflare.py)
  (2026-10-11) mints per-environment deploy tokens with the same nested shape
  and `Individual Workers Editor`, taking the ID from `GET
  /accounts/{account_id}/workers/workers`, and notes the Workers "Must already
  exist; tokens cannot create Workers".

Group IDs are stable in practice, but read them from the catalogue at setup
time rather than hard-coding them.

### The shape

```json
{
  "effect": "allow",
  "resources": {
    "com.cloudflare.api.account.<account id>": {
      "com.cloudflare.edge.worker.script.<worker id>": "*"
    }
  },
  "permission_groups": [{ "id": "<Individual Workers Editor id>" }]
}
```

Several Workers go as several keys in the inner map. `<worker id>` is the
Worker's immutable ID: `id` from
[`GET /accounts/{account_id}/workers/workers`](https://developers.cloudflare.com/api/resources/workers/subresources/beta/subresources/workers/methods/list/)
("Immutable ID of the Worker"), which is the same value as `tag` from
[`GET /accounts/{account_id}/workers/scripts`](https://developers.cloudflare.com/api/resources/workers/subresources/scripts/methods/list/)
("The immutable ID of the script"; that endpoint's `id` is the name). In
Terraform it is the `id` of
[`cloudflare_worker`](https://github.com/cloudflare/terraform-provider-cloudflare/blob/main/docs/resources/worker.md).
Because it is immutable, deleting and recreating a Worker invalidates every
token scoped to it, even under the same name.

### Confirming it from a dashboard-made token

Once the account exists:

1. In the dashboard, Manage Account > Account API Tokens > Create Token. Add
   a Workers permission with role Editor, scope "Specified Workers", and pick
   one existing Worker. Create it; the secret isn't needed.

2. With the local admin token (needs `Account API Tokens Read`), find the
   token and print its policies:

   ```sh
   curl -sS -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
     "https://api.cloudflare.com/client/v4/accounts/$ACCOUNT_ID/tokens" \
     | jq '.result[] | {id, name, policies}'
   ```

3. Compare the resource key with the Worker's `id`:

   ```sh
   curl -sS -H "Authorization: Bearer $CLOUDFLARE_API_TOKEN" \
     "https://api.cloudflare.com/client/v4/accounts/$ACCOUNT_ID/workers/workers" \
     | jq '.result[] | {id, name}'
   ```

4. Delete the test token.

## 2. What fnox can express

From the [Cloudflare lease docs](https://fnox.jdx.dev/leases/cloudflare.html)
and the
[backend source](https://github.com/jdx/fnox/blob/ca3bf33bc941f11d9e957a9eaca9c26e017698b8/crates/fnox-core/src/lease_backends/cloudflare.rs)
at the latest change (fnox v1.52.0, 2026-12-07):

- `token_type = "account"` mints under `/accounts/<account_id>/tokens`, which
  the Individual Workers roles require.
- Explicit `policies[].resources` is `IndexMap<String, String>`: each key maps
  to a string. The nested value above can't be written, and per Alchemy a
  top-level Worker key fails with 500. So explicit per-Worker policies don't
  work in fnox today.
- With no `policies`, fnox verifies the parent, reads it with `GET
  {tokens_path}/{id}`, and copies each policy's `resources` as raw JSON,
  dropping permission groups whose name contains "API Tokens" (and any policy
  left empty). Nested resources survive. This needs the parent to read its own
  details, which `Account API Tokens Write` should allow (the list endpoint
  accepts Read or Write).
- The child is named `fnox-lease-<label>` and lasts at most 24 hours; fnox
  deletes it on revoke.

So a parent holding exactly "Individual Workers Editor on this deployment's
Workers" plus `Account API Tokens Write` yields a child with exactly the
Worker scope. A small upstream change (accept a JSON value, not a string, in
`resources`) would allow explicit policies too.

## 3. What `Account API Tokens Write` reaches

- The catalogue gives `Account API Tokens Read` and `Write` only the scope
  `com.cloudflare.api.account`
  ([Alchemy catalogue](https://github.com/alchemy-run/alchemy/blob/main/packages/cloudflare/src/ApiToken/PermissionGroups.ts)).
  There is no way to limit them to some tokens.
- [List](https://developers.cloudflare.com/api/resources/accounts/subresources/tokens/methods/list/):
  "List Account Owned API tokens created for this account", accepting Read or
  Write. Only "Callers with `com.cloudflare.api.account.token.list_self`
  permission only receive tokens they created"; the docs don't say which
  callers have it.
- [Update](https://developers.cloudflare.com/api/resources/accounts/subresources/tokens/methods/update/),
  [delete](https://developers.cloudflare.com/api/resources/accounts/subresources/tokens/methods/delete/)
  and [roll](https://developers.cloudflare.com/api/resources/accounts/subresources/tokens/subresources/value/methods/update/)
  each accept `Account API Tokens Write` and any `token_id`, with no stated
  restriction to tokens the caller created. Roll ("Roll the Account Owned API
  token secret") returns the new token value.
- [Account-owned tokens](https://developers.cloudflare.com/fundamentals/api/get-started/account-owned-tokens/):
  "Super Administrators can view and manage all account API tokens in a
  respective account, other members can only view and manage tokens which
  they created", and members "may only grant account API tokens permissions
  which are a subset of their own". These describe members, not tokens; how
  they apply to a token calling the API isn't documented.

The answer isn't established. Taking the docs at face value, a staging parent
can list every account token, delete or downgrade production's parent and
children (denial of service), and roll production's parent and receive its
new secret, which would give it production's permissions. Whether Cloudflare
blocks any of this (a creator check, or a subset check on roll) needs a live
test.

### Testing it once the account exists

With two account tokens, A (`Account API Tokens Write` plus Individual
Workers Editor on Worker X) and B (Individual Workers Editor on Worker Y,
created by the admin token), using A:

1. `GET /accounts/{id}/tokens`: does B appear?
2. `GET /accounts/{id}/tokens/{B}`: are B's policies readable?
3. `PUT /accounts/{id}/tokens/{B}/value`: does the roll succeed and return a
   secret? If so, does that secret deploy to Worker Y?
4. `PUT /accounts/{id}/tokens/{B}` with B's policies narrowed, then moved
   to Worker X (within A's own scope): which succeed?
5. `DELETE /accounts/{id}/tokens/{B}`.

## What it means for the design

- **Agreed point 10 stands and is confirmed:** the Workers must exist before
  their tokens, and only product-level Admin (the local admin token) can
  create them. Setup reads each Worker's immutable ID after creating it.
- **Point 8 needs two refinements:** the roles are the `Individual Workers
  Content Read-Only` and `Individual Workers Editor` groups (not account-wide
  `Workers Editor`), keyed by Worker ID nested under the account; and the
  leases omit `policies` so the child inherits the parent's scope, because
  fnox can't express the nested key. Each parent token therefore holds
  exactly its child's scope plus `Account API Tokens Write`.
- **Recreating a Worker breaks its tokens:** a drift fix or `pulumi up` that
  replaces the Worker needs setup rerun. The infra program should protect the
  Workers from replacement.
- **Cross-environment isolation is unproven:** if the test above shows a
  parent can roll or edit tokens it didn't create, one environment's parent
  can take over another's, and GitHub environment protection no longer
  separates staging from production. The fallback is one Cloudflare account
  per environment (not checked here: whether the free plan allows that
  comfortably). In the lab it may be acceptable
  to record the risk and accept it; the setup ticket should run the test and
  decide.
- Routes and custom domains, if the shop gets any, also need `Workers Routes
  Write` on the zone in both parent and child.
