#!/usr/bin/env bash
# The pulumi:* task templates (root .config/mise.toml): run Pulumi for one
# Deployment, from the Pulumi program's directory, apps/<app>/<component>.
#
# Usage: pulumi-task.sh setup|preview|deploy|drift
#
# The Deployment's directory, environments/<environment>/<app>, holds its
# pin (deployment.toml) and stack config: $DEPLOY_DEPLOYMENT_DIR when set, as
# deploy.py run sets it to the pinning checkout's (in CI, this script runs
# from a worktree of the release, whose environments/ is as it was then);
# otherwise this checkout's.
#
# - setup: create the stack named after $DEPLOY_ENVIRONMENT, if missing.
#   `stack init` can't take --config-file, so it deletes the stack file it
#   leaves beside the program; the real one is the Deployment's.
# - preview, deploy: download the assets of the release that the
#   Deployment's deployment.toml pins, unpack each
#   <name>.tar.gz into <name>/ beside it, and run `pulumi preview` or
#   `pulumi up` with them in $DEPLOY_ASSETS (.cache/deploy-assets, relative
#   to the program). A Pulumi app may export `url`; deploy passes it to the
#   workflow as the step output `url` (in $GITHUB_OUTPUT, when set), so a
#   job can show it as its environment's URL. Apps without it set none.
# - drift: `pulumi refresh --preview-only --expect-no-changes`, which reads
#   the live state (plain `preview --expect-no-changes` doesn't).
#
# Each logs in to Pulumi Cloud first: through GitHub OIDC when the job can
# request a token (a personal token for $PULUMI_USER in $PULUMI_ORG),
# otherwise with the user's own login. Every stack is qualified with
# $PULUMI_ORG, so a local login with another default organisation still acts
# on CI's stacks. GitHub releases download with GITHUB_TOKEN in CI and the
# user's `gh` login locally.
#
# An app wraps its credentials around Pulumi through two variables, so these
# templates know no cloud: each Pulumi command of preview, deploy and drift
# runs under $PULUMI_EXEC (a command prefix, such as `fnox exec --`), and
# $PULUMI_AFTER runs afterwards whatever Pulumi's result, its own exit code
# ignored.
set -euo pipefail

# CI forces colour for readable logs, but Pulumi's Python host parses the
# output of `uv export` as TOML, and uv then colours that too: Pulumi fails
# with "TOML files cannot contain control characters".
unset CLICOLOR_FORCE

die() {
  echo "pulumi-task: $*" >&2
  exit 1
}

action=${1:?usage: pulumi-task.sh setup|preview|deploy|drift}
: "${DEPLOY_ENVIRONMENT:?set DEPLOY_ENVIRONMENT to the environment to act on}"
stack=$DEPLOY_ENVIRONMENT
# The Pulumi Cloud organisation that owns every stack, and the user CI's
# OIDC login acts as, set here once for all four templates; the environment
# can override them.
PULUMI_ORG=${PULUMI_ORG:-kerson}
PULUMI_USER=${PULUMI_USER:-CallumKerson}
# Fully qualified (the project comes from Pulumi.yaml), so a local run can't
# reach a same-named stack in the user's default organisation.
qualified=$PULUMI_ORG/$stack

root=$(git rev-parse --show-toplevel)
program=${PWD#"$root"/}
[[ $program == apps/*/* ]] || die "run from an app's Pulumi program (apps/<app>/<component>), not $program"
app=${program#apps/}
app=${app%%/*}
deployment=${DEPLOY_DEPLOYMENT_DIR:-$root/environments/$DEPLOY_ENVIRONMENT/$app}
# Absolute: Pulumi reads a relative --config-file from the program's
# directory, and a missing file as empty config.
config=$deployment/Pulumi.$DEPLOY_ENVIRONMENT.yaml

login() {
  if [[ -n ${ACTIONS_ID_TOKEN_REQUEST_URL:-} && -n ${ACTIONS_ID_TOKEN_REQUEST_TOKEN:-} ]]; then
    local token
    token=$(curl -fsS -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
      "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=urn:pulumi:org:$PULUMI_ORG" | jq -r .value)
    # A personal token for $PULUMI_USER, scoped to $PULUMI_ORG: the issuer's
    # allow policy on the organisation names that user.
    pulumi login https://api.pulumi.com --oidc-token "$token" \
      --oidc-org "$PULUMI_ORG" --oidc-user "$PULUMI_USER"
  fi
}

download() {
  [[ -f $deployment/deployment.toml ]] || die "no Deployment of $app in $DEPLOY_ENVIRONMENT"
  local version archive
  version=$(sed -n 's/^version *= *"\(.*\)"$/\1/p' "$deployment/deployment.toml")
  [[ -n $version ]] || die "$deployment/deployment.toml pins no version"
  # Relative to the program, so the paths Pulumi records for the bundles'
  # files are the same on every machine and run, and an unchanged release
  # previews as no change.
  export DEPLOY_ASSETS=.cache/deploy-assets
  rm -rf "$DEPLOY_ASSETS"
  mkdir -p "$DEPLOY_ASSETS"
  trap 'rm -rf "$DEPLOY_ASSETS"' EXIT
  gh release download "$app-v$version" --dir "$DEPLOY_ASSETS"
  for archive in "$DEPLOY_ASSETS"/*.tar.gz; do
    [[ -e $archive ]] || continue
    mkdir "${archive%.tar.gz}"
    tar -xzf "$archive" -C "${archive%.tar.gz}"
  done
}

require_config() {
  [[ -f $config ]] || die "missing stack config $config"
}

# Pulumi under the app's credentials, then its clean-up.
run_pulumi() {
  local status=0
  # shellcheck disable=SC2086 # each is a command line, split into words
  ${PULUMI_EXEC:-} pulumi "$@" --stack "$qualified" --config-file "$config" --non-interactive || status=$?
  if [[ -n ${PULUMI_AFTER:-} ]]; then
    # shellcheck disable=SC2086
    $PULUMI_AFTER || true
  fi
  return "$status"
}

# After a deploy, the stack's `url` output as the step output `url`, if the
# app exports one. Outputs come from Pulumi Cloud's state, so this needs the
# Pulumi login but not the app's credentials ($PULUMI_EXEC).
output_url() {
  [[ -n ${GITHUB_OUTPUT:-} ]] || return 0
  local url
  if url=$(pulumi stack output url --stack "$qualified" --non-interactive 2>/dev/null) &&
    [[ -n $url ]]; then
    echo "url=$url" >>"$GITHUB_OUTPUT"
  fi
}

case $action in
  setup)
    login
    pulumi stack select --stack "$qualified" --non-interactive >/dev/null 2>&1 ||
      pulumi stack init --stack "$qualified" --non-interactive
    rm -f "Pulumi.$stack.yaml"
    ;;
  preview)
    require_config
    login
    download
    run_pulumi preview --diff
    ;;
  deploy)
    require_config
    login
    download
    run_pulumi up --yes --diff
    output_url
    ;;
  drift)
    require_config
    login
    run_pulumi refresh --preview-only --expect-no-changes
    ;;
  *) die "unknown action $action" ;;
esac
