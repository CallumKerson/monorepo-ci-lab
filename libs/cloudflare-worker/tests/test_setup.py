import json
import os
import stat
from itertools import count
from pathlib import Path
from typing import Any

import pytest
from cloudflare_worker import setup

ACCOUNT = "acct123"
ACCOUNT_KEY = f"com.cloudflare.api.account.{ACCOUNT}"
ACCOUNT_SCOPE = "com.cloudflare.api.account"
# The Deployment's secrets file, as deploy.py setup passes it.
CONFIG = Path("/repo/environments/staging/shop/fnox.toml")
ZONE_SCOPE = "com.cloudflare.api.account.zone"
# (name, ID, scope): a zone group may share an account group's name.
GROUPS = [
    ("Account API Tokens Write", "tokens-write-id", ACCOUNT_SCOPE),
    ("Individual Workers Editor", "editor-id", ACCOUNT_SCOPE),
    ("Individual Workers Editor", "zone-editor-id", ZONE_SCOPE),
    ("Individual Workers Content Read-Only", "read-only-id", ACCOUNT_SCOPE),
    ("Workers Editor", "account-wide-editor-id", ACCOUNT_SCOPE),
]


class FakeCloudflare:
    """An account's Workers and tokens, behind Cloudflare's API paths."""

    def __init__(self) -> None:
        self.ids = count(1)
        self.workers: dict[str, str] = {}  # name -> tag
        self.tokens: dict[str, dict[str, Any]] = {}  # id -> token
        self.requests: list[tuple[str, str]] = []
        self.groups = list(GROUPS)

    def __call__(self, method: str, path: str, body: Any = None) -> Any:
        self.requests.append((method, path))
        base = f"/accounts/{ACCOUNT}"
        match method, path.removeprefix(base):
            case "GET", "/workers/workers":
                return [{"id": tag, "name": name} for name, tag in self.workers.items()]
            case "POST", "/workers/workers":
                tag = f"tag{next(self.ids)}"
                self.workers[body["name"]] = tag
                return {"id": tag, "name": body["name"], "subdomain": body.get("subdomain")}
            case "GET", "/tokens/permission_groups":
                return [
                    {"id": id_, "name": name, "scopes": [scope]} for name, id_, scope in self.groups
                ]
            case "GET", "/tokens":
                # In no particular order, as Cloudflare doesn't promise one.
                return [
                    {"id": id_, "name": t["name"], "issued_on": t.get("issued_on", "")}
                    for id_, t in reversed(self.tokens.items())
                ]
            case "POST", "/tokens":
                n = next(self.ids)
                id_ = f"token{n}"
                issued_on = f"2026-12-09T00:00:{n:02}Z"
                self.tokens[id_] = {**body, "value": f"secret-{id_}", "issued_on": issued_on}
                return {"id": id_, "name": body["name"], "value": f"secret-{id_}"}
            case "DELETE", other if other.startswith("/tokens/"):
                del self.tokens[other.removeprefix("/tokens/")]
                return {"id": other.removeprefix("/tokens/")}
        raise AssertionError(f"unexpected request: {method} {path}")

    def token_named(self, name: str) -> dict[str, Any]:
        [token] = [t for t in self.tokens.values() if t["name"] == name]
        return token


@pytest.fixture
def cloudflare(monkeypatch: pytest.MonkeyPatch) -> FakeCloudflare:
    fake = FakeCloudflare()
    monkeypatch.setattr(setup, "cloudflare", fake)
    return fake


@pytest.fixture
def fnox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A `fnox` on PATH that records each call's arguments, standard input
    and global config directory."""
    log = tmp_path / "fnox.log"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    script = bin_dir / "fnox"
    script.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        "config_dir = os.environ.get('FNOX_CONFIG_DIR')\n"
        "call = {'args': sys.argv[1:], 'stdin': sys.stdin.read(), 'config_dir': config_dir,\n"
        "        'config_dir_files': os.listdir(config_dir) if config_dir else None}\n"
        f"with open({str(log)!r}, 'a') as log:\n"
        "    log.write(json.dumps(call) + '\\n')\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("DEPLOY_GITHUB_ENVIRONMENT", "shop-staging")
    monkeypatch.setenv("DEPLOY_PREVIEW_GITHUB_ENVIRONMENT", "shop-staging-preview")
    monkeypatch.setenv("DEPLOY_FNOX_CONFIG", str(CONFIG))
    return log


def fnox_calls(log: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def secrets_set(log: Path) -> dict[str, str]:
    """The last value set for each profile's CLOUDFLARE_API_TOKEN."""
    found = {}
    for call in fnox_calls(log):
        args = call["args"]
        assert args[:2] == ["-c", str(CONFIG)], args
        assert args[4:] == ["set", "CLOUDFLARE_API_TOKEN", "--provider", "age"], args
        found[args[args.index("-P") + 1]] = call["stdin"]
    return found


def run_setup() -> None:
    setup.main(["--account-id", ACCOUNT, "shop-api-staging", "shop-web-staging"])


def test_creates_missing_workers_on_the_workers_dev_subdomain(cloudflare, fnox):
    cloudflare.workers["shop-api-staging"] = "existing-tag"

    run_setup()

    assert cloudflare.workers["shop-api-staging"] == "existing-tag"
    assert "shop-web-staging" in cloudflare.workers
    creates = [r for r in cloudflare.requests if r[0] == "POST" and r[1].endswith("/workers")]
    assert len(creates) == 1


def test_mints_a_deploy_and_a_preview_parent_scoped_to_the_workers(cloudflare, fnox):
    cloudflare.workers.update({"shop-api-staging": "api-tag", "shop-web-staging": "web-tag"})

    run_setup()

    workers = {
        ACCOUNT_KEY: {
            "com.cloudflare.edge.worker.script.api-tag": "*",
            "com.cloudflare.edge.worker.script.web-tag": "*",
        }
    }
    for environment, role in [
        ("shop-staging", "editor-id"),
        ("shop-staging-preview", "read-only-id"),
    ]:
        token = cloudflare.token_named(f"cloudflare-worker-setup {environment}")
        assert token["policies"] == [
            {
                "effect": "allow",
                "resources": {ACCOUNT_KEY: "*"},
                "permission_groups": [{"id": "tokens-write-id"}],
            },
            {"effect": "allow", "resources": workers, "permission_groups": [{"id": role}]},
        ]


def test_encrypts_each_parent_into_its_profile_of_the_secrets_file(cloudflare, fnox):
    run_setup()

    assert secrets_set(fnox) == {
        "deploy": cloudflare.token_named("cloudflare-worker-setup shop-staging")["value"],
        "preview": cloudflare.token_named("cloudflare-worker-setup shop-staging-preview")["value"],
    }


def test_keeps_tokens_out_of_fnox_s_arguments_and_its_global_config(cloudflare, fnox):
    run_setup()

    tokens = {t["value"] for t in cloudflare.tokens.values()}
    for call in fnox_calls(fnox):
        assert not [arg for arg in call["args"] if arg in tokens]
        # An empty global config directory, so only the secrets file counts.
        assert call["config_dir"] is not None
        assert call["config_dir_files"] == []


def parents(cloudflare: FakeCloudflare, environment: str) -> list[str]:
    """The IDs of an environment's parents, oldest first."""
    name = f"cloudflare-worker-setup {environment}"
    found = [(t["issued_on"], id_) for id_, t in cloudflare.tokens.items() if t["name"] == name]
    return [id_ for _, id_ in sorted(found)]


def test_a_rerun_keeps_the_parent_main_may_still_hold(cloudflare, fnox):
    cloudflare.tokens["admin"] = {"name": "admin token"}
    run_setup()
    first = {e: parents(cloudflare, e) for e in ["shop-staging", "shop-staging-preview"]}

    run_setup()

    assert cloudflare.workers
    assert "admin" in cloudflare.tokens
    for environment, [earlier] in first.items():
        assert parents(cloudflare, environment)[0] == earlier
        assert len(parents(cloudflare, environment)) == 2
    assert set(secrets_set(fnox).values()) == {
        cloudflare.tokens[parents(cloudflare, e)[-1]]["value"] for e in first
    }


def test_a_rerun_deletes_all_but_the_two_newest_parents(cloudflare, fnox):
    cloudflare.tokens["admin"] = {"name": "admin token"}
    run_setup()
    run_setup()
    second = {e: parents(cloudflare, e) for e in ["shop-staging", "shop-staging-preview"]}

    run_setup()

    assert "admin" in cloudflare.tokens
    assert len(cloudflare.tokens) == 5
    for environment, [_, newer] in second.items():
        assert parents(cloudflare, environment)[0] == newer


def test_prints_nothing(cloudflare, fnox, capsys: pytest.CaptureFixture[str]):
    run_setup()

    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize(
    "variable",
    ["DEPLOY_GITHUB_ENVIRONMENT", "DEPLOY_PREVIEW_GITHUB_ENVIRONMENT", "DEPLOY_FNOX_CONFIG"],
)
def test_a_missing_deploy_variable_fails_before_any_change(
    cloudflare, fnox, monkeypatch: pytest.MonkeyPatch, variable: str
):
    monkeypatch.delenv(variable)

    with pytest.raises(SystemExit):
        run_setup()

    assert not cloudflare.requests
    assert not fnox_calls(fnox)


def test_reads_the_account_from_the_fnox_lease(
    cloudflare, fnox, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    (tmp_path / "fnox.toml").write_text(
        f'[leases.cloudflare]\ntype = "cloudflare"\naccount_id = "{ACCOUNT}"\n'
    )
    monkeypatch.chdir(tmp_path)

    setup.main(["shop-api-staging"])

    assert "shop-api-staging" in cloudflare.workers


def test_an_ambiguous_account_permission_group_fails_before_any_token_change(cloudflare, fnox):
    cloudflare.groups.append(("Individual Workers Editor", "other-editor-id", ACCOUNT_SCOPE))

    with pytest.raises(SystemExit, match="Individual Workers Editor"):
        run_setup()

    assert not cloudflare.tokens
    assert not fnox_calls(fnox)
