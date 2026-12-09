"""Prepare a Cloudflare account for an app's Workers in one environment.

    cloudflare-worker-setup [--account-id ID] WORKER...

An app's `setup` task runs this locally (see the task contract in the root
.config/mise.toml). It is idempotent:

1. It creates each named Worker that doesn't exist yet, with its workers.dev
   subdomain on. Pulumi (WorkerDeployment) then manages what runs on it, but
   never the Worker itself, so per-Worker tokens keep working.
2. It mints two account-owned parent tokens, each holding `Account API Tokens
   Write`, so fnox can lease short-lived children from it, plus a role on
   exactly these Workers: `Individual Workers Editor` for deploys, and
   `Individual Workers Content Read-Only` for previews and drift checks.
3. It pipes each straight into `fnox set CLOUDFLARE_API_TOKEN`, which
   encrypts it into the Deployment's secrets file, $DEPLOY_FNOX_CONFIG: the
   deploy parent under profile `deploy` (GitHub environment
   $DEPLOY_GITHUB_ENVIRONMENT), the preview one under `preview`
   ($DEPLOY_PREVIEW_GITHUB_ENVIRONMENT). The maintainer commits the file.
4. It keeps the newest two parents for each environment, the one just made
   and the one before it, which main's committed file may still hold until
   the new file merges, and deletes older ones. So merge the file's pull
   request before the next run.

A token created with an API token can't hold `Account API Tokens Write`, so
this authenticates with the account's Global API Key, from CLOUDFLARE_EMAIL and
CLOUDFLARE_API_KEY. It never prints a token, or writes one unencrypted.

The account defaults to the one the Cloudflare lease names in ./fnox.toml, the
app's only copy of it (fnox can't read a lease's account from anywhere else).
"""

import argparse
import json
import os
import subprocess
import tempfile
import tomllib
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

API = "https://api.cloudflare.com/client/v4"
TOKEN_PREFIX = "cloudflare-worker-setup "
TOKENS_WRITE = "Account API Tokens Write"
DEPLOY_ROLE = "Individual Workers Editor"
PREVIEW_ROLE = "Individual Workers Content Read-Only"
SECRET = "CLOUDFLARE_API_TOKEN"
ZONE_SCOPE = "com.cloudflare.api.account.zone"


def cloudflare(method: str, path: str, body: Any = None) -> Any:
    """Call Cloudflare's API with the Global API Key; return the result, every page of a list."""
    results: list[Any] = []
    page = 1
    while True:
        separator = "&" if "?" in path else "?"
        url = f"{API}{path}{separator}page={page}" if method == "GET" else f"{API}{path}"
        request = urllib.request.Request(
            url,
            method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={
                "X-Auth-Email": os.environ["CLOUDFLARE_EMAIL"],
                "X-Auth-Key": os.environ["CLOUDFLARE_API_KEY"],
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(request) as response:
                reply = json.load(response)
        except urllib.error.HTTPError as error:
            # The error body names what failed; it never holds a token.
            raise SystemExit(f"{method} {path}: {error.code} {error.read().decode()}") from None
        result = reply["result"]
        if not isinstance(result, list):
            return result
        results += result
        info = reply.get("result_info") or {}
        if page >= info.get("total_pages", 1):
            return results
        page += 1


def lease_account_id(fnox_config: Path) -> str:
    """The account ID of the Cloudflare lease in a fnox config."""
    leases = tomllib.loads(fnox_config.read_text()).get("leases", {})
    ids = [lease["account_id"] for lease in leases.values() if lease.get("type") == "cloudflare"]
    if len(ids) != 1:
        raise SystemExit(f"{fnox_config} must have exactly one Cloudflare lease")
    return ids[0]


def ensure_workers(account: str, names: list[str]) -> dict[str, str]:
    """Each Worker's tag (its immutable ID), creating the ones that are missing."""
    workers = f"/accounts/{account}/workers/workers"
    existing = {w["name"]: w["id"] for w in cloudflare("GET", workers)}
    for name in names:
        if name not in existing:
            body = {"name": name, "subdomain": {"enabled": True}}
            existing[name] = cloudflare("POST", workers, body)["id"]
    return {name: existing[name] for name in names}


def group_ids(permission_groups: list[dict[str, Any]], names: list[str]) -> dict[str, str]:
    """The ID of each named permission group an account token can hold.

    Names aren't unique across scopes (a zone group can share an account
    group's name), so zone groups are dropped first, and a name that is still
    missing or ambiguous fails rather than picking one.
    """
    usable = [
        g
        for g in permission_groups
        if not all(scope.startswith(ZONE_SCOPE) for scope in g.get("scopes") or [""])
    ]
    found = {}
    for name in names:
        ids = [g["id"] for g in usable if g["name"] == name]
        if len(ids) != 1:
            raise SystemExit(f"expected one account permission group {name!r}, found {len(ids)}")
        found[name] = ids[0]
    return found


def parent_policies(account: str, tags: list[str], groups: dict[str, str], role: str) -> list:
    account_key = f"com.cloudflare.api.account.{account}"
    workers = {f"com.cloudflare.edge.worker.script.{tag}": "*" for tag in tags}
    return [
        {
            "effect": "allow",
            "resources": {account_key: "*"},
            "permission_groups": [{"id": groups[TOKENS_WRITE]}],
        },
        {
            "effect": "allow",
            "resources": {account_key: workers},
            "permission_groups": [{"id": groups[role]}],
        },
    ]


def store(config: Path, profile: str, value: str) -> None:
    """Encrypt `value` into `config`'s `profile` as SECRET, through fnox's
    standard input, so it is in no command line.

    With an empty global config directory, so only `config` counts.
    """
    with tempfile.TemporaryDirectory() as empty:
        subprocess.run(
            ["fnox", "-c", str(config), "-P", profile, "set", SECRET, "--provider", "age"],
            input=value,
            text=True,
            check=True,
            stdout=subprocess.DEVNULL,
            env={**os.environ, "FNOX_CONFIG_DIR": empty},
        )


def replace_parent(
    account: str, environment: str, policies: list, config: Path, profile: str
) -> None:
    """Mint a parent for GitHub environment `environment` and encrypt it into
    `config`'s `profile`.

    The newest earlier parent stays, as main's committed file may still hold
    it until the new file merges; any older ones go.
    """
    name = f"{TOKEN_PREFIX}{environment}"
    tokens = f"/accounts/{account}/tokens"
    earlier = sorted(
        (t for t in cloudflare("GET", tokens) if t["name"] == name),
        key=lambda t: t["issued_on"],
    )
    token = cloudflare("POST", tokens, {"name": name, "policies": policies})
    store(config, profile, token["value"])
    for old in earlier[:-1]:
        cloudflare("DELETE", f"{tokens}/{old['id']}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--account-id", help="the Cloudflare account (default: ./fnox.toml's)")
    parser.add_argument("workers", nargs="+", metavar="WORKER", help="the app's Workers")
    args = parser.parse_args(argv)
    try:
        deploy = os.environ["DEPLOY_GITHUB_ENVIRONMENT"]
        preview = os.environ["DEPLOY_PREVIEW_GITHUB_ENVIRONMENT"]
        config = Path(os.environ["DEPLOY_FNOX_CONFIG"])
    except KeyError as missing:
        raise SystemExit(f"{missing} is not set") from None
    account = args.account_id or lease_account_id(Path("fnox.toml"))

    tags = list(ensure_workers(account, args.workers).values())
    permission_groups = cloudflare("GET", f"/accounts/{account}/tokens/permission_groups")
    groups = group_ids(permission_groups, [TOKENS_WRITE, DEPLOY_ROLE, PREVIEW_ROLE])
    deploy_policies = parent_policies(account, tags, groups, DEPLOY_ROLE)
    replace_parent(account, deploy, deploy_policies, config, "deploy")
    preview_policies = parent_policies(account, tags, groups, PREVIEW_ROLE)
    replace_parent(account, preview, preview_policies, config, "preview")


if __name__ == "__main__":
    main()
