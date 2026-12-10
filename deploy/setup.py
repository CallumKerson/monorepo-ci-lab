"""Set up a Deployment: its GitHub environments, an FNOX_AGE_KEY for each when
the app has a `setup` task, then that task. The `//deploy:setup` task in mise.

Local only, safe to rerun, and never prints a private key: each one goes
only through pipes, to 1Password ($DEPLOY_OP_VAULT) and `gh secret set`.
"""

import datetime
import json
import os
import subprocess
import sys
import tomllib
import urllib.parse
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import deploy
import release

AGE_KEY = "FNOX_AGE_KEY"
BRANCHES_ONLY = {"protected_branches": False, "custom_branch_policies": True}


def api(path: str, body: Mapping[str, Any] | None = None, method: str | None = None) -> Any:
    """Call GitHub's API through gh: GET, or POST with `body`, unless `method`
    says otherwise. None for no content or a GET's 404; a write's 404 raises."""
    method = method or ("GET" if body is None else "POST")
    data = "" if body is None else json.dumps(body)
    try:
        text = release.gh(
            "api", "--method", method, path, *(["--input", "-"] if data else []), input=data
        )
    except subprocess.CalledProcessError as error:
        if method == "GET" and "(HTTP 404)" in error.stderr:
            return None
        raise
    return json.loads(text) if text.strip() else None


def github_environments(app: str, environment: str) -> dict[str, str]:
    """Each profile's GitHub environment: deploy's, then preview's (and drift's)."""
    return {"deploy": f"{app}-{environment}", "preview": f"{app}-{environment}-preview"}


def apply_github_environment(repo: str, name: str, branches: list[str] | None) -> None:
    """Create or update GitHub environment `name` so that only `branches` may
    deploy from it, or any branch when None. Changes only what differs."""
    path = f"/repos/{repo}/environments/{urllib.parse.quote(name, safe='')}"
    policy = None if branches is None else BRANCHES_ONLY
    current = api(path)
    if current is None or current.get("deployment_branch_policy") != policy:
        # The PUT resets anything it leaves out, such as required reviewers.
        api(path, {"deployment_branch_policy": policy}, method="PUT")
        print(f"{name}: {'created' if current is None else 'set its branch policy'}")
    if branches is None:
        return
    policies = api(f"{path}/deployment-branch-policies?per_page=100")["branch_policies"]
    have = {p["name"] for p in policies if p["type"] == "branch"}
    for branch in branches:
        if branch not in have:
            api(f"{path}/deployment-branch-policies", {"name": branch, "type": "branch"})
            print(f"{name}: allowed branch {branch}")
    for p in policies:
        if p["type"] != "branch" or p["name"] not in branches:
            api(f"{path}/deployment-branch-policies/{p['id']}", method="DELETE")
            print(f"{name}: removed {p['type']} {p['name']}")


def recipient(config: Mapping[str, Any], profile: str) -> str | None:
    """The age recipient of `profile` in a secrets file's `config`, if any."""
    providers = config.get("profiles", {}).get(profile, {}).get("providers", {})
    return next((r for provider in providers.values() for r in provider["recipients"]), None)


def has_age_key(repo: str, github_environment: str) -> bool:
    name = urllib.parse.quote(github_environment, safe="")
    return api(f"/repos/{repo}/environments/{name}/secrets/{AGE_KEY}") is not None


def new_identity() -> tuple[str, str]:
    """A new post-quantum age identity, its secret key line only, and its
    public key. Only through pipes."""
    lines = release.run("age-keygen").splitlines()
    identity = next(line for line in lines if line.startswith("AGE-SECRET-KEY-"))
    return identity, release.run("age-keygen", "-y", input=identity).strip()


def save_age_key(repo: str, github_environment: str, identity: str, public: str) -> None:
    """Save the identity in 1Password ($DEPLOY_OP_VAULT), then as FNOX_AGE_KEY.

    Through standard input only; `op` echoes, so its output is hidden.
    """
    vault = os.environ["DEPLOY_OP_VAULT"]
    today = datetime.datetime.now(datetime.UTC).strftime("%Y-%m-%d")
    title = f"{repo} {github_environment} {AGE_KEY} {today} {public.removeprefix('age1pq1')[:12]}"
    notes = (
        f"The age identity in GitHub environment {github_environment}'s {AGE_KEY}, made"
        f" {today}. Its public key: {public}. Each new key gets an item of its own, so older"
        " ones may remain: the current one is the item whose public key matches the"
        " recipient for this GitHub environment in the Deployment's secrets file on main."
    )
    fields = [
        {"id": "password", "type": "CONCEALED", "purpose": "PASSWORD", "label": "password"},
        {"id": "notesPlain", "type": "STRING", "purpose": "NOTES", "label": "notesPlain"},
    ]
    item = {
        "title": title,
        "category": "PASSWORD",
        "fields": [fields[0] | {"value": identity}, fields[1] | {"value": notes}],
    }
    saved = subprocess.run(
        ["op", "item", "create", "--vault", vault, "-"],
        input=json.dumps(item),
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if saved.returncode != 0:
        sys.exit(
            f"couldn't save {title} in 1Password vault {vault}: `op item create` exited"
            f" {saved.returncode} (its output is hidden, as it may hold the key);"
            " check `op whoami` and the vault's name"
        )
    stored = subprocess.run(
        ["gh", "secret", "set", AGE_KEY, "--env", github_environment, "--repo", repo],
        input=identity,
        text=True,
        stdout=subprocess.DEVNULL,
    )
    if stored.returncode != 0:
        sys.exit(f"couldn't set {github_environment}'s {AGE_KEY} with `gh secret set`")


def read_secrets_file(path: Path, new_keys: bool) -> dict[str, Any]:
    """The secrets file at `path`, if any; exits when it's broken. New keys
    replace every profile it may have, so then it needs only to be TOML with
    tables of profiles, whatever their shape, and none of it is kept."""
    if not new_keys:
        return deploy.read_secrets_file(path)
    try:
        profiles = tomllib.loads(deploy.read(path) or "").get("profiles", {})
    except tomllib.TOMLDecodeError:
        profiles = None
    if not isinstance(profiles, dict) or not all(isinstance(p, dict) for p in profiles.values()):
        sys.exit(f"{path} isn't TOML with a table for each profile, so setup can't replace it")
    return {}


def toml_string(value: str) -> str:
    """`value` as a TOML basic string, keeping any non-ASCII as it is."""
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def render_fnox_config(profiles: Mapping[str, Any]) -> str:
    """A secrets file holding `profiles`, in the shape `check` allows. Names
    are bare keys: `check` allows no others."""
    parts = [
        "# This Deployment's secrets, age-encrypted, one profile per GitHub\n"
        "# environment: `deploy` and `preview`. Each recipient is the public half of\n"
        f"# that environment's {AGE_KEY}. Written by `mise run //deploy:setup`.\n"
    ]
    for name in deploy.PROFILES:
        if name not in profiles:
            continue
        for provider, settings in profiles[name].get("providers", {}).items():
            recipients = ", ".join(toml_string(r) for r in settings["recipients"])
            parts.append(
                f"[profiles.{name}.providers.{provider}]\n"
                f'type = "age"\nrecipients = [{recipients}]\n'
            )
        # Only ciphertext: each value is age-encrypted to the recipient.
        if encrypted := profiles[name].get("secrets"):
            lines = [
                f"{variable} = {{ "
                + ", ".join(f"{key} = {toml_string(value)}" for key, value in fields.items())
                + " }"
                for variable, fields in encrypted.items()
            ]
            parts.append(f"[profiles.{name}.secrets]\n" + "\n".join(lines) + "\n")
    return "\n".join(parts)


def setup(environment: str, app: str, new_keys: str = "false") -> None:
    """Prepare a Deployment, and exit as the app's `setup` task does.

    For an app with a `setup` task, gives each profile a new key pair when it
    lacks a recipient or FNOX_AGE_KEY, or every one when `new_keys` is
    "true". A new key drops its profile's old secrets for the task to write
    again.
    """
    config = deploy.environments()
    if environment not in config["order"]:
        sys.exit(f"environment {environment} isn't in environments.toml's order")
    apps = release.find_apps()
    if app not in apps:
        sys.exit(f"{app} isn't an app")
    root = apps[app]
    tasks = release.task_names()
    if deploy.kind(root, tasks) is None:
        sys.exit(
            f"{app} isn't deployable (it needs `preview` and `deploy` tasks, or a `pages` task)"
        )
    if "GH_TOKEN" not in os.environ:
        os.environ["GH_TOKEN"] = release.run("gh", "auth", "token").strip()
    branches = config.get(environment, {}).get("branches")
    if branches == []:
        sys.exit(
            f"{environment}'s `branches` in environments.toml is empty, so no branch could"
            " deploy: list at least one, or remove the key to let any branch deploy"
        )
    repo = release.repository()
    previews = f"//{root}:preview" in tasks
    has_setup = f"//{root}:setup" in tasks
    names = github_environments(app, environment)
    path = (deploy.ENVIRONMENTS / environment / app / deploy.SECRETS_FILE).resolve()
    # Before any change, so a missing vault or a broken secrets file changes nothing.
    secrets = read_secrets_file(path, new_keys == "true") if has_setup else {}
    needed = [
        profile
        for profile in deploy.PROFILES
        if has_setup
        and (profile == "deploy" or previews)
        and (
            new_keys == "true"
            or recipient(secrets, profile) is None
            or not has_age_key(repo, names[profile])
        )
    ]
    if needed and not os.environ.get("DEPLOY_OP_VAULT"):
        sys.exit(
            f"set DEPLOY_OP_VAULT to the 1Password vault for the new {AGE_KEY} of "
            + " and ".join(names[profile] for profile in needed)
        )
    apply_github_environment(repo, names["deploy"], branches)
    if previews:
        apply_github_environment(repo, names["preview"], None)
    if not has_setup:
        return
    for profile in deploy.PROFILES:
        if profile not in needed:
            if recipient(secrets, profile) is not None:
                print(f"{names[profile]}: kept its {AGE_KEY}")
            continue
        identity, public = new_identity()
        save_age_key(repo, names[profile], identity, public)
        secrets.setdefault("profiles", {})[profile] = {
            "providers": {"age": {"type": "age", "recipients": [public]}}
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_fnox_config(secrets["profiles"]))
        print(f"{names[profile]}: new {AGE_KEY}, with its public key in {path.name}")
    os.environ["DEPLOY_FNOX_CONFIG"] = str(path)
    deploy.run_task(app, environment, "setup")


def main() -> None:
    args = sys.argv[1:]
    if len(args) != setup.__code__.co_argcount:
        sys.exit("usage: setup.py <environment> <app> <new keys: true|false>: see //deploy:setup")
    os.chdir(release.run("git", "rev-parse", "--show-toplevel").strip())
    setup(*args)


if __name__ == "__main__":
    main()
