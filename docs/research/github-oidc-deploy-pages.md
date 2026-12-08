# GitHub OIDC subjects and deploy-pages with custom environments

Research for #221, under the deployment map #220. Checked on 2026-12-08
against GitHub's docs, the `actions/deploy-pages` v5.0.1 source and a
probe run in this repo.

## Summary

1. **Yes.** A job that names an environment with `deployment: false` gets
   the same OIDC `sub` as one that creates a deployment:
   `…:environment:<name>`. But this repo uses GitHub's immutable subject
   format, so the subject is
   `repo:CallumKerson@12272439/monorepo-ci-lab@1469419826:environment:shop-staging-preview`,
   not `repo:CallumKerson/monorepo-ci-lab:environment:shop-staging-preview`.
2. **Yes.** `actions/deploy-pages` deploys from a job whose environment is
   not `github-pages`. pages-site can use `pages-site-production` like any
   other deployment. The catch: the `github-pages` environment's branch
   policy then guards nothing, so `pages-site-production` needs its own.

## 1. OIDC subject with `deployment: false`

### What the docs say

- The OIDC reference says the subject "includes the environment name when
  the job references an environment", in the form
  `repo:ORG-NAME/REPO-NAME:environment:ENVIRONMENT-NAME`, and that the
  `ref` and `pull_request` forms apply "only if the job doesn't reference
  an environment".
  ([OIDC reference: example subject claims](https://docs.github.com/en/actions/reference/security/oidc#example-subject-claims))
- `deployment: false` keeps "full access to environment secrets and
  variables" and creates no deployment object; wait timers and required
  reviewers still apply, and custom deployment protection rule apps make
  the job fail.
  ([Using environments without deployments](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/control-deployments#using-environments-without-deployments))
- Neither page says outright what `deployment: false` does to the OIDC
  token, so the probe below settles it.

### Immutable subjects

- Repositories created after 15 July 2026 use an immutable default subject
  that adds the owner and repository IDs:
  `repo:OWNER@OWNER-ID/REPO@REPO-ID:…`. Older repositories can opt in, and
  renames and transfers move to it. The IDs can't be removed, even with
  `include_claim_keys`.
  ([OIDC reference: immutable subject claims](https://docs.github.com/en/actions/reference/security/oidc#immutable-subject-claims))
- This repo has it on:
  `gh api repos/CallumKerson/monorepo-ci-lab/actions/oidc/customization/sub`
  returns `{"use_default":true,"use_immutable_subject":true,"sub_claim_prefix":"repo:CallumKerson@12272439/monorepo-ci-lab@1469419826"}`.

### Probe

[Run 48096276755](https://github.com/CallumKerson/monorepo-ci-lab/actions/runs/48096276755)
of `.github/workflows/research-probe.yaml` on this branch ran one job per
`deployment` value against the same environment, `oidc-probe-preview`, on
a push to `research/github-oidc-deploy-pages`. Both printed the same
claims:

```json
{
  "sub": "repo:CallumKerson@12272439/monorepo-ci-lab@1469419826:environment:oidc-probe-preview",
  "environment": "oidc-probe-preview",
  "ref": "refs/heads/research/github-oidc-deploy-pages",
  "event_name": "push"
}
```

Only the `deployment: true` job left a deployment in the environment's
history, so `deployment: false` was honoured and did not change the
token.

### Pulumi Cloud

- Pulumi's issuer policies match claims such as `sub` and `aud`, with `*`,
  `?` and `.` wildcards; deny beats allow. For GitHub, Pulumi recommends
  `sub` = `<subject claim prefix>:*` and `aud` = `urn:pulumi:org:<org>`.
  ([Pulumi: OIDC issuer authorisation policies](https://www.pulumi.com/docs/administration/concepts/oidc-issuers/#authorization-policies),
  [Pulumi: GitHub OIDC issuer](https://www.pulumi.com/docs/administration/guides/oidc-issuers/github/))
- So a preview policy can match one deployment exactly
  (`<prefix>:environment:shop-staging-preview`) or every preview
  (`<prefix>:environment:*-preview`). With personal tokens, every policy
  issues the same user's token, so this separates nothing in the lab, as
  the map already says.

## 2. `actions/deploy-pages` outside `github-pages`

### What the source and docs say

- The action never reads the job's environment. `src/internal/context.js`
  reads only the run ID, repository, SHA, actor, action ID, token, API
  URLs, artifact name and preview flag. It mints an OIDC token and sends
  it with the artifact ID to `POST /repos/{owner}/{repo}/pages/deployments`
  (`src/internal/api-client.js`), where GitHub checks the claims.
  ([context.js](https://github.com/actions/deploy-pages/blob/v5.0.1/src/internal/context.js),
  [api-client.js](https://github.com/actions/deploy-pages/blob/v5.0.1/src/internal/api-client.js))
- The README: "The deployment should target the `github-pages` environment
  (you may use a different environment name if needed, but this is not
  recommended.)" It gives no reason. It also says that with a branch
  source, the deployment must come from that branch "unless your
  environment is protected", and that with GitHub Actions as the source,
  protecting the environment is recommended and set up by default.
  ([deploy-pages README: security considerations](https://github.com/actions/deploy-pages/blob/v5.0.1/README.md#security-considerations))
- This repo's Pages site uses `build_type: workflow` (GitHub Actions as
  the source), and its `github-pages` environment has a custom branch
  policy.

### Probe

The same run's `pages` job used a new environment,
`pages-probe-production`, with no protection rules, on the research
branch. It built and uploaded `pages-site-v0.1.0` (the live release, so
the site didn't change) and ran `actions/deploy-pages` v5.0.1 with the
permissions the release workflow uses (`pages: write`, `id-token: write`).
It logged "Created deployment" and "Reported success!", the URL
`https://callumkerson.github.io/monorepo-ci-lab/` and a GitHub deployment
in `pages-probe-production`. Both probe environments were deleted
afterwards.

So:

- A custom environment name works.
- The `github-pages` environment's branch policy did not apply: a branch
  that policy doesn't allow deployed the live site. With GitHub Actions as
  the source, the only branch guard on a Pages deployment is the
  environment the job names.
- The deployment history moves to the named environment.

## What this means for the design (#220)

- **Item 7 and item 8 (Pulumi OIDC subjects):** previews can keep their
  own subject through `<app>-<environment>-preview` with
  `deployment: false`. Any subject written down (spec, setup command,
  Pulumi policy) must use the immutable prefix
  `repo:CallumKerson@12272439/monorepo-ci-lab@1469419826`; best read it
  from the API rather than hard-code it.
- **pages-site needs no exception:** deploy from `pages-site-production`.
  The setup command must give it a branch policy, since nothing else stops
  another branch deploying the site; the protection rules from
  `environments.toml` already cover this, as long as pages-site gets them
  too. Once the release workflow's `pages` job moves to the flow,
  `github-pages` is unused and can be deleted.
