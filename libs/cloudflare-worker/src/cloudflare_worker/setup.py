"""Prepare a Cloudflare account for an app's Workers in one environment.

    cloudflare-worker-setup [--account-id ID] WORKER...

Run locally by an app's `setup` task; idempotent. It creates any missing
Worker, then mints two parent tokens scoped to these Workers (deploy and
read-only preview), each able to lease children, and encrypts them into
$DEPLOY_FNOX_CONFIG's `deploy` and `preview` profiles. It keeps the previous
parents until the new file merges, so merge that before the next run.

Authenticates with the Global API Key (CLOUDFLARE_EMAIL, CLOUDFLARE_API_KEY):
an API token can't grant `Account API Tokens Write`. Never prints a token.
The account defaults to the one in ./fnox.toml's lease.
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

    Zone groups are dropped; a name still missing or ambiguous fails.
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
    """Encrypt `value` into `config`'s `profile` as SECRET, through standard input."""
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
    """Mint a parent for `environment` and encrypt it into `config`'s `profile`.

    Keeps the newest earlier parent, which main may still hold; deletes older ones.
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
