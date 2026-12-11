#!/usr/bin/env bash
# The pulumi:* task templates: run Pulumi for one Deployment, from the
# program's directory, apps/<app>/<component>.
#
# Usage: pulumi-task.sh setup|preview|deploy|drift
#
# preview, deploy and drift unpack the pinned release's assets into
# $DEPLOY_ASSETS: refreshing a Worker re-hashes its bundle from there.
# deploy writes the stack's `url` output, if any, to $GITHUB_OUTPUT.
#
# Apps add credentials through $PULUMI_EXEC (a command prefix, such as
# `fnox exec --`) and $PULUMI_AFTER (run afterwards, whatever the result).
set -euo pipefail

# Pulumi parses `uv export` output as TOML, which colour codes break.
unset CLICOLOR_FORCE

die() {
  echo "pulumi-task: $*" >&2
  exit 1
}

action=${1:?usage: pulumi-task.sh setup|preview|deploy|drift}
: "${DEPLOY_ENVIRONMENT:?set DEPLOY_ENVIRONMENT to the environment to act on}"
stack=$DEPLOY_ENVIRONMENT
PULUMI_ORG=${PULUMI_ORG:-kerson}
PULUMI_USER=${PULUMI_USER:-CallumKerson}
# Qualified, so a local run can't reach a stack in another organisation.
qualified=$PULUMI_ORG/$stack

root=$(git rev-parse --show-toplevel)
program=${PWD#"$root"/}
[[ $program == apps/*/* ]] || die "run from an app's Pulumi program (apps/<app>/<component>), not $program"
app=${program#apps/}
app=${app%%/*}
# deploy.py sets it to the pinning checkout's, as CI runs from the release.
deployment=${DEPLOY_DEPLOYMENT_DIR:-$root/environments/$DEPLOY_ENVIRONMENT/$app}
# Absolute: Pulumi reads a missing --config-file as empty config.
config=$deployment/Pulumi.$DEPLOY_ENVIRONMENT.yaml

login() {
  if [[ -n ${ACTIONS_ID_TOKEN_REQUEST_URL:-} && -n ${ACTIONS_ID_TOKEN_REQUEST_TOKEN:-} ]]; then
    local token
    token=$(curl -fsS -H "Authorization: bearer $ACTIONS_ID_TOKEN_REQUEST_TOKEN" \
      "$ACTIONS_ID_TOKEN_REQUEST_URL&audience=urn:pulumi:org:$PULUMI_ORG" | jq -r .value)
    pulumi login https://api.pulumi.com --oidc-token "$token" \
      --oidc-org "$PULUMI_ORG" --oidc-user "$PULUMI_USER"
  fi
}

download() {
  [[ -f $deployment/deployment.toml ]] || die "no Deployment of $app in $DEPLOY_ENVIRONMENT"
  local version archive
  version=$(sed -n 's/^version *= *"\(.*\)"$/\1/p' "$deployment/deployment.toml")
  [[ -n $version ]] || die "$deployment/deployment.toml pins no version"
  # Relative, so an unchanged release previews as no change on any machine.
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

# Reads Pulumi Cloud state, so needs no app credentials.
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
    # The real stack config is the Deployment's.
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
    download
    # Reads live state, unlike `preview --expect-no-changes`.
    run_pulumi refresh --preview-only --expect-no-changes
    ;;
  *) die "unknown action $action" ;;
esac
