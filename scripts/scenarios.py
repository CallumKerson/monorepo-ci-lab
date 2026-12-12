# /// script
# requires-python = ">=3.14"
# ///
"""Acceptance test for the PR pipeline: run each scenario as a mutation.

Each scenario commits a change, runs CI's commands in a fresh clone, and
records the selection, outcome and time. A harmless change must pass and
select exactly the expected projects; a breaking change must fail.

Caches are cold (empty) or warm (main's, restored read-only, as on a PR).

Usage: uv run scripts/scenarios.py [--runs N] [--only 1,2]
"""

import argparse
import csv
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ALL = "ALL"

# --- Edits -------------------------------------------------------------------
# An edit is data: ("replace", path, old, new), ("pin", path, tool, version),
# ("append", path, text), ("restore", path, ref) or ("cmd", argv...).
# apply_edit interprets it.

Edit = tuple


def replace(path: str, old: str, new: str) -> Edit:
    return ("replace", path, old, new)


def pin(path: str, tool: str, version: str) -> Edit:
    """Set a tool's version in a mise config, whatever it is now.

    So Renovate's bumps don't break scenarios. Pick an old version.
    """
    return ("pin", path, tool, version)


def append(path: str, text: str) -> Edit:
    return ("append", path, text)


def restore(path: str, ref: str = "main") -> Edit:
    return ("restore", path, ref)


def cmd(cwd: str, *argv: str) -> Edit:
    """Run argv in a project directory, with that project's tools."""
    return ("cmd", cwd, *argv)


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    expected: frozenset[str] | str  # project IDs, or ALL
    harmless: tuple[Edit, ...]
    breaking: tuple[Edit, ...] = ()
    setup: tuple[Edit, ...] = ()  # committed as the base before the change
    acceptable: frozenset[str] | str | None = None  # wider selection that is still OK


PY_AGENT = "apps/py-agent/src/py_agent/__init__.py"
PY_COMMON = "libs/py-common/src/py_common/__init__.py"
TS_CORE = "libs/ts-core/src/index.ts"
TS_UI = "libs/ts-ui-kit/src/index.ts"
TS_LAMBDA = "apps/ts-lambda/src/index.ts"
GO_COMMON = "libs/go-common/common.go"
GO_SERVICE_TEST = "apps/go-service/main_test.go"
RS_CORE = "libs/rs-core/src/lib.rs"
RS_TOOL = "apps/rs-tool/src/main.rs"

SHOP_ROUTES_JSON = "apps/shop/api/routes.json"
SHOP_ROUTES_RS = "apps/shop/api/src/routes.rs"
SHOP_INFRA = "apps/shop/infra/src/shop_infra/__init__.py"
SHOP_STAGING_PIN = "environments/staging/shop/deployment.toml"
# pages-site needs no secrets, so setup never writes it a secrets file.
PAGES_SECRETS = "environments/production/pages-site/fnox.toml"
# A new file: commits take only tracked files, so stage it first.
STAGE_PAGES_SECRETS = cmd("environments", "git", "add", "production/pages-site/fnox.toml")
CLOUDFLARE_WORKER = "libs/cloudflare-worker/src/cloudflare_worker/__init__.py"
RELEASE_CONVENTIONS = "libs/release-conventions/src/release_conventions/__init__.py"
SHOP_TS = frozenset({"node:@mono/shop-client", "node:@mono/shop-web", "custom:shop"})
SHOP_ALL = frozenset(
    {"custom:shop", "cargo:shop-api", "node:@mono/shop-client", "node:@mono/shop-web"}
)

TS_ALL = frozenset(
    f"node:@mono/{p}"
    for p in ("ts-core", "ts-ui-kit", "web-ui", "ts-lambda", "ts-cli", "pages-site")
)
# Every uv workspace member, and the shop, whose infra component is one.
PY_ALL = frozenset(
    f"uv:{p}"
    for p in (
        "py-common",
        "py-cli",
        "py-lambda",
        "py-agent",
        "cloudflare-worker",
        "shop-infra",
        "release-conventions",
        "release",
        "deploy",
    )
) | {"custom:shop"}

SCENARIOS = (
    Scenario(
        "1",
        "py-agent (independent) file",
        frozenset({"uv:py-agent"}),
        harmless=(append(PY_AGENT, "\n\ndef echo(text: str) -> str:\n    return text\n"),),
        breaking=(append(PY_AGENT, "\n\ndef count(text: str) -> int:\n    return text\n"),),
    ),
    Scenario(
        "2",
        "py-common public function",
        frozenset({"uv:py-common", "uv:py-cli", "uv:py-lambda"}),
        harmless=(
            append(
                PY_COMMON,
                '\n\ndef initials(person: Person) -> str:\n    return f"{person.first[:1]}{person.last[:1]}"\n',
            ),
        ),
        # Signature change; py-common's own tests are updated, so only its
        # dependents can catch it.
        breaking=(
            replace(
                PY_COMMON,
                'def greeting(person: Person, punctuation: str = "!") -> str:\n    return f"Hello, ',
                'def greeting(salutation: str, person: Person, punctuation: str = "!") -> str:\n    return f"{salutation}, ',
            ),
            replace(
                "libs/py-common/tests/test_common.py",
                'greeting(Person("Ada", "Lovelace"))',
                'greeting("Hello", Person("Ada", "Lovelace"))',
            ),
        ),
    ),
    Scenario(
        "3",
        "ts-core export",
        TS_ALL | SHOP_TS,
        harmless=(
            append(
                TS_CORE,
                "\nexport function clamp(n: number, lo: number, hi: number): number {\n"
                "  return Math.min(hi, Math.max(lo, n));\n}\n",
            ),
        ),
        # Renamed export used by web-ui and ts-cli; ts-core's tests follow it.
        breaking=(
            replace(TS_CORE, "export function slugify(", "export function toSlug("),
            replace("libs/ts-core/src/index.test.ts", "slugify", "toSlug"),
            replace("libs/ts-core/src/index.test.ts", "expect(slugify(", "expect(toSlug("),
        ),
    ),
    Scenario(
        "4",
        "ts-ui-kit component",
        frozenset(
            {
                "node:@mono/ts-ui-kit",
                "node:@mono/web-ui",
                "node:@mono/shop-web",
                "node:@mono/pages-site",
                "custom:shop",
            }
        ),
        harmless=(append(TS_UI, '\nexport const VERSION = "0.1.0";\n'),),
        # Prop rename that web-ui still uses; the kit's own code and tests follow.
        breaking=(
            replace(TS_UI, "  pence: number;\n}", "  amount: number;\n}"),
            replace(TS_UI, "{ label, pence }: PriceTagProps", "{ label, amount }: PriceTagProps"),
            replace(TS_UI, "formatMoney(pence)", "formatMoney(amount)"),
            replace(TS_UI, "pence: orderTotal(order)", "amount: orderTotal(order)"),
            replace("libs/ts-ui-kit/src/index.test.ts", "pence: 1500", "amount: 1500"),
        ),
    ),
    Scenario(
        "5",
        "ts-lambda handler (an app nothing depends on)",
        frozenset({"node:@mono/ts-lambda"}),
        harmless=(append(TS_LAMBDA, '\nexport const RUNTIME = "nodejs24.x";\n'),),
    ),
    Scenario(
        "6",
        "go-common function",
        frozenset(
            {
                "go:github.com/CallumKerson/monorepo-ci-lab/libs/go-common",
                "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-cli",
            }
        ),
        harmless=(
            append(
                GO_COMMON,
                "\n// Max returns the larger of a and b.\nfunc Max(a, b int) int {\n"
                "\tif a > b {\n\t\treturn a\n\t}\n\treturn b\n}\n",
            ),
        ),
        breaking=(
            replace(
                GO_COMMON, "func Title(s string) string {", "func Title(s, sep string) string {"
            ),
            replace(
                GO_COMMON,
                'strings.Join(strings.Fields(s), " ")',
                "strings.Join(strings.Fields(s), sep)",
            ),
            replace(
                "libs/go-common/common_test.go",
                'Title("hello  wORLD")',
                'Title("hello  wORLD", " ")',
            ),
        ),
    ),
    Scenario(
        "7",
        "rs-core pub fn",
        # shop-client and shop-web through the client's edge to shop-api.
        frozenset({"cargo:rs-core", "cargo:rs-cli"}) | SHOP_ALL,
        harmless=(
            replace(
                RS_CORE,
                "#[cfg(test)]",
                "pub fn longest(words: &[&str]) -> usize {\n    words.iter().map(|w| w.len()).max().unwrap_or(0)\n}\n\n#[cfg(test)]",
            ),
        ),
        breaking=(
            replace(
                RS_CORE,
                "pub fn stats(values: &[f64]) -> Stats {",
                "pub fn stats(values: &[f64], scale: f64) -> Stats {",
            ),
            replace(
                RS_CORE,
                "Stats { count, mean }\n",
                "Stats {\n        count,\n        mean: mean * scale,\n    }\n",
            ),
            replace(RS_CORE, "stats(&[1.0, 2.0, 3.0])", "stats(&[1.0, 2.0, 3.0], 1.0)"),
            replace(RS_CORE, "stats(&[]).mean", "stats(&[], 1.0).mean"),
        ),
    ),
    Scenario(
        "8",
        "rs-tool only",
        frozenset({"cargo:rs-tool"}),
        harmless=(
            replace(
                RS_TOOL,
                "    #[test]\n    fn empty_is_zero() {",
                '    #[test]\n    fn is_deterministic() {\n        assert_eq!(checksum(b"x"), checksum(b"x"));\n    }\n\n'
                "    #[test]\n    fn empty_is_zero() {",
            ),
        ),
        breaking=(
            replace(RS_TOOL, 'assert_eq!(checksum(b""), 0);', 'assert_eq!(checksum(b""), 1);'),
        ),
    ),
    Scenario(
        "9",
        "docs only",
        frozenset(),  # docs/** is in affected_ignore
        harmless=(append("docs/architecture.md", "\nMore detail to come.\n"),),
        # Built at run time so no spell checker (or a pre-commit fix) can correct
        # the fixture itself.
        breaking=(append("docs/architecture.md", "\nThis is " + "te" + "h plan.\n"),),
    ),
    Scenario(
        "10",
        "root .config/mise.toml",
        ALL,
        harmless=(
            replace(".config/mise.toml", "# Root of the monorepo:", "# Root of this monorepo:"),
        ),
    ),
    Scenario(
        "11",
        "ts-cli dependency bump (package.json and pnpm-lock.yaml), as Renovate makes it",
        frozenset({"node:@mono/ts-cli"}),
        acceptable=TS_ALL | SHOP_TS,
        # Dependencies are pinned exactly, so the base pins the previous kleur.
        setup=(cmd("apps/ts-cli", "pnpm", "add", "kleur@4.1.4", "--filter", "@mono/ts-cli"),),
        harmless=(restore("apps/ts-cli/package.json"), restore("pnpm-lock.yaml")),
    ),
    Scenario(
        "12a",
        "Cargo.lock change (itoa, through serde_json)",
        # The crates that lock serde_json, and shop-api's dependents.
        frozenset({"cargo:rs-cli", "cargo:rs-tool"}) | SHOP_ALL,
        setup=(cmd("libs/rs-core", "cargo", "update", "-p", "itoa", "--precise", "1.0.14"),),
        harmless=(restore("Cargo.lock"),),
    ),
    Scenario(
        "12b",
        "uv.lock change (jmespath, through py-lambda's powertools)",
        frozenset({"uv:py-lambda"}),
        setup=(cmd("apps/py-lambda", "uv", "lock", "--upgrade-package", "jmespath==1.0.1"),),
        harmless=(restore("uv.lock"),),
    ),
    Scenario(
        "12c",
        "uv.lock change (pygments, through pytest)",
        # The root dev group can't be attributed, so all (jdx/mise#16405).
        PY_ALL,
        setup=(cmd("libs/py-common", "uv", "lock", "--upgrade-package", "pygments==2.18.0"),),
        harmless=(restore("uv.lock"),),
    ),
    Scenario(
        "13",
        "TOML config in one app",
        frozenset({"cargo:rs-tool"}),
        harmless=(
            replace(
                "apps/rs-tool/Cargo.toml",
                "edition.workspace = true\n",
                'edition.workspace = true\ndescription = "Checksum tool"\n',
            ),
        ),
        breaking=(append("apps/rs-tool/Cargo.toml", "\n[broken\n"),),
    ),
    Scenario(
        "14",
        "two independent languages at once",
        frozenset({"uv:py-agent", "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-service"}),
        harmless=(
            append(PY_AGENT, "\n\ndef echo(text: str) -> str:\n    return text\n"),
            append(
                "apps/go-service/main.go",
                '\n// Version is the service version.\nconst Version = "0.1.0"\n',
            ),
        ),
        breaking=(
            append(PY_AGENT, "\n\ndef count(text: str) -> int:\n    return text\n"),
            replace(GO_SERVICE_TEST, 'rec.Body.String() != "ok"', 'rec.Body.String() != "okay"'),
        ),
    ),
    Scenario("15", "no-op re-push (same tree as base)", frozenset(), harmless=()),
    Scenario(
        "16",
        "shop API contract (app group, declared edge to the client)",
        SHOP_ALL,
        harmless=(append(SHOP_ROUTES_RS, "\n// Served by the shop API.\n"),),
        # A new route in the API and its contract, but not in the client.
        breaking=(
            replace(SHOP_ROUTES_JSON, '"GET /stats"]', '"GET /stats", "GET /basket"]'),
            replace(SHOP_ROUTES_RS, '"GET /stats"]', '"GET /stats", "GET /basket"]'),
        ),
    ),
    Scenario(
        "17",
        "shop group config ([env] its components inherit)",
        frozenset({"custom:shop"}),
        harmless=(replace("apps/shop/.config/mise.toml", "localhost:8080", "localhost:8081"),),
        # The client checks SHOP_API_URL. With warm caches, a component whose
        # key missed the group's [env] would restore its earlier pass.
        breaking=(
            replace("apps/shop/.config/mise.toml", "http://localhost:8080", "localhost:8080"),
        ),
    ),
    Scenario(
        "21",
        "root README only",
        frozenset(),  # in affected_ignore
        harmless=(append("README.md", "\nRun `mise run lint` before pushing.\n"),),
    ),
    Scenario(
        "22",
        "root LICENSE only",
        frozenset(),  # in affected_ignore
        harmless=(append("LICENSE", "\nSee README.md for what this covers.\n"),),
    ),
    Scenario(
        "23",
        "Renovate config only",
        frozenset(),  # in affected_ignore
        harmless=(
            replace(
                ".github/renovate.json", '"extends"', '"timezone": "Europe/London",\n  "extends"'
            ),
        ),
    ),
    # Tool bumps, as Renovate makes them: only the projects that use the tool.
    Scenario(
        "18",
        "lint tool bump (tombi)",
        frozenset(),  # .config/mise/** is in affected_ignore
        harmless=(pin(".config/mise/conf.d/lint.toml", "tombi", "1.11.1"),),
    ),
    Scenario(
        "19",
        "Python toolset bump (uv)",
        # The projects whose config includes toolsets/python.toml.
        PY_ALL | {"custom:scripts", "custom:environments"},
        harmless=(pin("toolsets/python.toml", "uv", "0.13.8"),),
    ),
    Scenario(
        "20",
        "Go toolset bump (golangci-lint)",
        frozenset(
            {
                "go:github.com/CallumKerson/monorepo-ci-lab/libs/go-common",
                "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-cli",
                "go:github.com/CallumKerson/monorepo-ci-lab/apps/go-service",
            }
        ),
        harmless=(pin("toolsets/go.toml", "golangci-lint", "2.14.0"),),
    ),
    Scenario(
        "32",
        "mise lock file only (a checksum refresh)",
        # In affected_ignore.
        frozenset(),
        harmless=(append(".config/mise.lock", "\n# Refreshed by mise lock.\n"),),
    ),
    Scenario(
        "24",
        "root tsconfig.base.json (a project ts-core depends on)",
        TS_ALL | SHOP_TS | {"custom:root-tsconfig"},
        harmless=(
            replace(
                "tsconfig.base.json",
                '"types": []',
                '"types": [],\n    "noFallthroughCasesInSwitch": true',
            ),
        ),
    ),
    Scenario(
        "25",
        "dev dependency bump (pytest), as Renovate makes it",
        # Every uv workspace member, and environments through deploy; not
        # scripts, which isn't a member.
        PY_ALL | {"custom:environments"},
        harmless=(
            replace("pyproject.toml", '"pytest==9.2.0"', '"pytest==9.1.0"'),
            cmd("libs/py-common", "uv", "lock"),
        ),
    ),
    Scenario(
        "26",
        "hk-only linter config (typos)",
        frozenset(),  # in affected_ignore; tier 1 checks every file
        harmless=(append(".config/typos.toml", "\n# Words to accept go above.\n"),),
    ),
    # Deployments: environments/ has no edge to any app, so a Deployment
    # changes only when its pin does, and an app change deploys nothing.
    Scenario(
        "27",
        "Deployment's first pin, as a Deploy pull request makes it",
        frozenset({"custom:environments"}),
        # The shop is unpinned until a release can deploy it. A release tag
        # on this commit, which has the shop's deploy tasks, stands in for one.
        harmless=(
            cmd("environments", "git", "tag", "--force", "shop-v0.0.0-scenario"),
            append(SHOP_STAGING_PIN, 'version = "0.0.0-scenario"\n'),
        ),
        # A release from before the shop could deploy.
        breaking=(append(SHOP_STAGING_PIN, 'version = "0.2.0"\n'),),
    ),
    Scenario(
        "28",
        "shop infra component (its Pulumi program)",
        frozenset({"uv:shop-infra", "custom:shop"}),
        harmless=(append(SHOP_INFRA, "\n\n# Deployed by the pulumi:* task templates.\n"),),
        # The web Worker bound to itself rather than its environment's API.
        breaking=(
            replace(
                SHOP_INFRA, 'service_binding("SHOP_API", api)', 'service_binding("SHOP_API", web)'
            ),
        ),
    ),
    Scenario(
        "29",
        "cloudflare-worker library (shared Pulumi code)",
        frozenset({"uv:cloudflare-worker", "uv:shop-infra", "custom:shop"}),
        harmless=(append(CLOUDFLARE_WORKER, "\n\n# Used by every Worker app's Pulumi program.\n"),),
        # Every Worker version dropped the bindings it was given, so the
        # shop's web Worker lost its environment's API (shop-infra's tests).
        breaking=(
            replace(CLOUDFLARE_WORKER, "all_bindings = list(bindings)", "all_bindings = []"),
        ),
    ),
    Scenario(
        "30",
        "Deployment secrets file, as setup writes it",
        frozenset({"custom:environments"}),
        # A placeholder for a post-quantum public key: the check reads no key.
        harmless=(
            append(
                PAGES_SECRETS,
                '[profiles.deploy.providers.age]\ntype = "age"\n'
                f'recipients = ["age1pq1{"q" * 58}"]\n',
            ),
            STAGE_PAGES_SECRETS,
        ),
        # A token in plain text at the top level, readable by every profile.
        breaking=(
            append(PAGES_SECRETS, '[secrets]\nTOKEN = { default = "plain" }\n'),
            STAGE_PAGES_SECRETS,
        ),
    ),
    Scenario(
        "31",
        "Pulumi task script (a project of one file)",
        # Its own project, so it selects only the Pulumi apps, not everything.
        frozenset({"custom:pulumi-task", "uv:shop-infra", "custom:shop"}),
        harmless=(append(".config/pulumi-task.sh", "\n# Run by every Pulumi app's tasks.\n"),),
    ),
    Scenario(
        "33",
        "release-conventions function (a library only the tooling uses)",
        # No app depends on it, so it releases nothing.
        frozenset({"uv:release-conventions", "uv:release", "uv:deploy", "custom:environments"}),
        harmless=(
            append(
                RELEASE_CONVENTIONS,
                '\n\ndef release_name(name: str, version: str) -> str:\n    return f"{name} v{version}"\n',
            ),
        ),
        # The title changes; the library's own test is updated, so only the
        # release tool's tests can catch release commits it no longer finds.
        breaking=(
            replace(
                RELEASE_CONVENTIONS,
                'return f"chore(release): {name} v{version}"',
                'return f"chore(release): {name} {version}"',
            ),
            replace(
                "libs/release-conventions/tests/test_conventions.py",
                '== "chore(release): app v1.2.0"',
                '== "chore(release): app 1.2.0"',
            ),
        ),
    ),
)

# --- Git and process helpers --------------------------------------------------


def run(
    argv: list[str], cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True)


def git(cwd: Path, *args: str) -> str:
    result = run(["git", *args], cwd)
    if result.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {result.stderr}")
    return result.stdout.strip()


def apply_edit(root: Path, edit: Edit) -> None:
    kind, *rest = edit
    match kind:
        case "replace":
            path, old, new = rest
            text = (root / path).read_text()
            if old not in text:
                raise ValueError(f"{path}: text to replace not found: {old!r}")
            (root / path).write_text(text.replace(old, new, 1))
        case "pin":
            path, tool, version = rest
            text = (root / path).read_text()
            # Matches `tool = "1.0"` and `tool = { version = "1.0", ... }`.
            pattern = rf'^({re.escape(tool)} = (?:\{{ version = )?")[^"]+"'
            text, count = re.subn(pattern, rf'\g<1>{version}"', text, count=1, flags=re.M)
            if not count:
                raise ValueError(f"{path}: no version found for {tool}")
            (root / path).write_text(text)
        case "append":
            path, text = rest
            with (root / path).open("a") as f:
                f.write(text)
        case "restore":
            path, ref = rest
            (root / path).write_text(git(root, "show", f"{ref}:{path}") + "\n")
        case "cmd":
            cwd, *argv = rest
            # --no-deps: the edits are what change the manifests, so the
            # project's install providers must not run against them first.
            result = run(["mise", "x", "--no-deps", "--", *argv], root / cwd, tool_env(root))
            if result.returncode != 0:
                raise RuntimeError(f"{' '.join(argv)}: {result.stderr[-2000:]}")


def commit_edits(root: Path, edits: Iterable[Edit], message: str) -> str:
    for edit in edits:
        apply_edit(root, edit)
    git(root, "add", "--update")
    git(
        root,
        "-c",
        "user.name=scenarios",
        "-c",
        "user.email=scenarios@invalid",
        "commit",
        "--quiet",
        "--allow-empty",
        "--no-verify",
        "-m",
        message,
    )
    return git(root, "rev-parse", "HEAD")


def tool_env(checkout: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {
        k: v for k, v in os.environ.items() if not k.startswith(("MISE_", "VIRTUAL_ENV", "GITHUB_"))
    }
    env |= {
        "MISE_TRUSTED_CONFIG_PATHS": str(checkout),
        "MISE_YES": "1",
        "CI": "1",
        "NO_COLOR": "1",
        "CARGO_TERM_COLOR": "never",
    }
    return env | (extra or {})


# --- Pipeline -------------------------------------------------------------------


@dataclass
class Caches:
    """Directories that CI restores; copied per run so runs cannot write them.

    With `remote`, every task cache hit comes from the server.
    """

    root: Path
    remote: dict[str, str] = field(default_factory=dict)

    @property
    def task(self) -> Path:
        return self.root / "mise-tasks"

    @property
    def go(self) -> Path:
        return self.root / "go-build"

    @property
    def target(self) -> Path:
        return self.root / "target"


@dataclass
class RunResult:
    scenario: str
    kind: str  # harmless or breaking
    cache: str  # cold or warm
    passed: bool
    tier1_passed: bool
    tier2_passed: bool
    selected: list[str]
    tasks: list[str]
    tier1_seconds: float
    tier2_seconds: float
    total_seconds: float
    log: str = field(repr=False, default="")


def clone_copy(src: Path, dst: Path) -> None:
    """Copy-on-write copy where the filesystem allows, cheap even for target/."""
    if dst.exists():
        shutil.rmtree(dst)
    if src.exists():
        # APFS clonefile on macOS; reflinks (or a plain copy) with GNU cp.
        clone = ["-c"] if sys.platform == "darwin" else ["--reflink=auto"]
        subprocess.run(["cp", *clone, "-R", str(src), str(dst)], check=True)
    else:
        dst.mkdir(parents=True)


def fresh_checkout(origin: Path, checkout: Path, head: str) -> None:
    if checkout.exists():
        shutil.rmtree(checkout)
    git(origin.parent, "clone", "--quiet", "--no-checkout", str(origin), str(checkout))
    git(checkout, "checkout", "--quiet", head)


def run_env(checkout: Path, run_dir: Path, caches: Caches) -> dict[str, str]:
    clone_copy(caches.go, run_dir / "go-build")
    if caches.target.exists():
        clone_copy(caches.target, checkout / "target")
    task_cache = run_dir / "mise-tasks" if caches.remote else caches.task
    return tool_env(
        checkout,
        {
            "MISE_TASK_CACHE_DIR": str(task_cache),
            "MISE_STATE_DIR": str(run_dir / "state"),
            "GOCACHE": str(run_dir / "go-build"),
        }
        | caches.remote,
    )


def timed(argv: list[str], cwd: Path, env: dict[str, str]) -> tuple[bool, float, str]:
    start = time.monotonic()
    result = run(argv, cwd, env)
    return result.returncode == 0, time.monotonic() - start, result.stdout + result.stderr


def affected_selection(
    checkout: Path, env: dict[str, str], base: str, head: str
) -> tuple[list[str], list[str]]:
    result = run(
        [
            "mise",
            "run",
            "--affected",
            "--affected-base",
            base,
            "--affected-head",
            head,
            "--affected-json",
            "test",
        ],
        checkout,
        env,
    )
    if result.returncode != 0:
        # mise could not build the graph (an unparsable manifest, say). In CI
        # the plan job fails, so the run fails closed.
        return ["<graph error>"], []
    data = json.loads(result.stdout)
    projects = sorted(p["id"] for p in data["projects"])
    tasks = sorted(t["name"] for t in data["tasks"])
    return projects, tasks


def tier2_command(base: str, head: str, cache_mode: str) -> list[str]:
    return [
        "mise",
        "run",
        "--affected",
        "--affected-base",
        base,
        "--affected-head",
        head,
        "--affected-explain",
        "--task-cache",
        cache_mode,
        "--continue-on-error",
        "test",
    ]


def run_pipeline(
    scenario: Scenario,
    kind: str,
    cache: str,
    origin: Path,
    base: str,
    head: str,
    work: Path,
    caches: Caches,
) -> RunResult:
    checkout = work / "checkout"
    run_dir = work / "run"
    if run_dir.exists():
        shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    fresh_checkout(origin, checkout, head)
    env = run_env(checkout, run_dir, caches)

    selected, tasks = affected_selection(checkout, env, base, head)
    graph_ok = selected != ["<graph error>"]
    t1_ok, t1_s, t1_log = timed(
        # As ci.yaml: .config/hk.pkl's "ci" hook on the files changed since base.
        ["mise", "run", "lint", "--base", base],
        checkout,
        env,
    )
    # PR runs read the task cache but never write it.
    t2_ok, t2_s, t2_log = timed(
        ["mise", "x", "--", *tier2_command(base, head, "read-only")], checkout, env
    )
    return RunResult(
        scenario.id,
        kind,
        cache,
        graph_ok and t1_ok and t2_ok,
        t1_ok,
        t2_ok,
        selected,
        tasks,
        round(t1_s, 2),
        round(t2_s, 2),
        round(t1_s + t2_s, 2),
        t1_log + "\n" + t2_log,
    )


def warm_caches(origin: Path, base: str, work: Path, remote: dict[str, str]) -> Caches:
    """Run the full suite on the base, as a push to main does, and keep its caches."""
    caches = Caches(work / "caches-warm", remote)
    if caches.root.exists():
        shutil.rmtree(caches.root)
    caches.root.mkdir(parents=True)
    checkout = work / "checkout"
    fresh_checkout(origin, checkout, base)
    env = tool_env(
        checkout,
        {
            "MISE_TASK_CACHE_DIR": str(caches.task),
            "MISE_STATE_DIR": str(work / "warm-state"),
            "GOCACHE": str(caches.go),
        }
        | remote
        # mise writes to a remote cache only from a push to a protected branch.
        | (TRUSTED_PUSH if remote else {}),
    )
    ok, seconds, log = timed(
        ["mise", "run", "--task-cache", "read-write", "//...:test"], checkout, env
    )
    if not ok:
        raise RuntimeError(f"warm-up run on base failed:\n{log[-4000:]}")
    shutil.move(checkout / "target", caches.target)
    print(f"warmed caches in {seconds:.1f}s", file=sys.stderr)
    return caches


TRUSTED_PUSH = {
    "GITHUB_ACTIONS": "true",
    "GITHUB_EVENT_NAME": "push",
    "GITHUB_REF_TYPE": "branch",
    "GITHUB_REF_PROTECTED": "true",
}


def remote_cache(url: str) -> dict[str, str]:
    """mise's remote task cache settings, in a namespace new to this run."""
    if not url:
        return {}
    return {
        "MISE_TASK_CACHE_REMOTE_URL": url,
        "MISE_TASK_CACHE_REMOTE_NAMESPACE": f"scenarios/{uuid.uuid4()}",
        # tool_env drops the caller's MISE_ variables, so pass the token on.
        "MISE_TASK_CACHE_REMOTE_TOKEN": os.environ.get("MISE_TASK_CACHE_REMOTE_TOKEN", ""),
    }


def cold_caches(work: Path) -> Caches:
    caches = Caches(work / "caches-cold")
    if caches.root.exists():
        shutil.rmtree(caches.root)
    caches.root.mkdir(parents=True)
    return caches


# --- Evaluation -----------------------------------------------------------------


def all_projects(origin: Path) -> frozenset[str]:
    result = run(["mise", "tasks", "graph", "--json"], origin, tool_env(origin))
    data = json.loads(result.stdout)
    projects = data["projects"] if isinstance(data, dict) else data
    return frozenset(p["id"] for p in projects)


def selection_ok(
    selected: Iterable[str], expected: frozenset[str] | str, everything: frozenset[str]
) -> bool:
    chosen = frozenset(selected)
    return chosen >= everything if expected == ALL else chosen == expected


def verdict(scenario: Scenario, results: list[RunResult], everything: frozenset[str]) -> dict:
    harmless = [r for r in results if r.kind == "harmless"]
    breaking = [r for r in results if r.kind == "breaking"]
    exact = all(selection_ok(r.selected, scenario.expected, everything) for r in harmless)
    acceptable = exact or (
        scenario.acceptable is not None
        and all(selection_ok(r.selected, scenario.acceptable, everything) for r in harmless)
    )
    return {
        "scenario": scenario.id,
        "title": scenario.title,
        "selected": harmless[0].selected if harmless else [],
        "selection": "exact" if exact else ("acceptable" if acceptable else "WRONG"),
        "harmless_passed": all(r.passed for r in harmless),
        "mutation": "n/a"
        if not scenario.breaking
        else ("caught" if all(not r.passed for r in breaking) else "NOT CAUGHT"),
    }


def median_seconds(results: list[RunResult], kind: str, cache: str) -> float | None:
    times = [r.total_seconds for r in results if r.kind == kind and r.cache == cache]
    return round(statistics.median(times), 2) if times else None


# --- Main -------------------------------------------------------------------------


def prepare_origin(work: Path) -> Path:
    origin = work / "origin"
    if origin.exists():
        shutil.rmtree(origin)
    git(work, "clone", "--quiet", "--no-local", str(REPO), str(origin))
    # Background maintenance races the checkouts' clones.
    git(origin, "config", "maintenance.auto", "false")
    git(origin, "config", "gc.auto", "0")
    # Test the commit this script runs from, whatever branch it is on: the
    # scenarios' "main" is that commit.
    git(origin, "checkout", "--quiet", "-B", "main", git(REPO, "rev-parse", "HEAD"))
    run(["mise", "trust", "--quiet", str(origin)], origin)
    return origin


def scenario_commits(origin: Path, scenario: Scenario, kind: str) -> tuple[str, str]:
    git(origin, "checkout", "--quiet", "--force", "main")
    git(origin, "checkout", "--quiet", "-B", f"scenario-{scenario.id}-{kind}")
    base = (
        commit_edits(origin, scenario.setup, f"base for scenario {scenario.id}")
        if scenario.setup
        else git(origin, "rev-parse", "HEAD")
    )
    edits = scenario.harmless if kind == "harmless" else scenario.breaking
    head = commit_edits(origin, edits, f"scenario {scenario.id} {kind}")
    return base, head


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--work",
        type=Path,
        default=Path(os.environ.get("TMPDIR", "/tmp")) / "monorepo-ci-scenarios",
    )
    parser.add_argument(
        "--runs", type=int, default=3, help="timed runs per harmless change and cache state"
    )
    parser.add_argument("--only", default="", help="comma-separated scenario IDs")
    parser.add_argument(
        "--caches", default="warm,cold", help="cache states to time: warm, cold or both"
    )
    parser.add_argument("--out", type=Path, default=REPO / "docs" / "results")
    parser.add_argument(
        "--remote-cache",
        default="",
        metavar="URL",
        help="warm runs read the task cache from this mise remote cache server only "
        "(token in MISE_TASK_CACHE_REMOTE_TOKEN); results go to scenarios-remote.*",
    )
    parser.add_argument(
        "--list", action="store_true", help="print the scenario IDs as a JSON list and exit"
    )
    args = parser.parse_args(argv)
    if args.list:
        # Written to $GITHUB_OUTPUT too, so the workflow step is one call.
        ids = json.dumps([s.id for s in SCENARIOS])
        print(ids)
        if out := os.environ.get("GITHUB_OUTPUT"):
            with open(out, "a") as f:
                f.write(f"ids={ids}\n")
        return 0

    args.work.mkdir(parents=True, exist_ok=True)
    args.out.mkdir(parents=True, exist_ok=True)
    wanted = set(filter(None, args.only.split(",")))
    scenarios = [s for s in SCENARIOS if not wanted or s.id in wanted]
    cache_states = [c for c in args.caches.split(",") if c]

    origin = prepare_origin(args.work)
    everything = all_projects(origin)
    main_head = git(origin, "rev-parse", "main")
    remote = remote_cache(args.remote_cache)
    caches = (
        {"warm": warm_caches(origin, main_head, args.work, remote)}
        if "warm" in cache_states
        else {}
    )

    all_results: list[RunResult] = []
    verdicts: list[dict] = []
    for scenario in scenarios:
        results: list[RunResult] = []
        kinds = ["harmless"] + (["breaking"] if scenario.breaking else [])
        for kind in kinds:
            base, head = scenario_commits(origin, scenario, kind)
            states = (
                cache_states
                if kind == "harmless"
                else ["warm" if "warm" in cache_states else "cold"]
            )
            for state in states:
                runs = args.runs if kind == "harmless" else 1
                for attempt in range(runs):
                    store = caches.get(state) or cold_caches(args.work)
                    result = run_pipeline(
                        scenario, kind, state, origin, base, head, args.work, store
                    )
                    results.append(result)
                    log = args.work / "logs" / f"{scenario.id}-{kind}-{state}-{attempt}.log"
                    log.parent.mkdir(exist_ok=True)
                    log.write_text(result.log)
                    print(
                        f"[{scenario.id}] {kind:8} {state}: {'pass' if result.passed else 'FAIL'} "
                        f"{result.total_seconds:6.2f}s selected={','.join(result.selected) or '-'}",
                        file=sys.stderr,
                    )
        v = verdict(scenario, results, everything)
        for state in cache_states:
            v[f"{state}_median_s"] = median_seconds(results, "harmless", state)
        verdicts.append(v)
        all_results.extend(results)

    stem = "scenarios-remote" if args.remote_cache else "scenarios"
    (args.out / f"{stem}.json").write_text(
        json.dumps(
            {"verdicts": verdicts, "runs": [asdict(r) | {"log": None} for r in all_results]},
            indent=2,
        )
        + "\n"
    )
    with (args.out / f"{stem}.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(verdicts[0]))
        writer.writeheader()
        writer.writerows(
            {k: (";".join(v) if isinstance(v, list) else v) for k, v in row.items()}
            for row in verdicts
        )

    print_table(verdicts)
    failures = [
        v
        for v in verdicts
        if v["selection"] == "WRONG" or v["mutation"] == "NOT CAUGHT" or not v["harmless_passed"]
    ]
    return 1 if failures else 0


def print_table(verdicts: list[dict]) -> None:
    keys = [k for k in verdicts[0] if k != "selected"]
    print("\t".join(keys))
    for v in verdicts:
        print("\t".join(str(v[k]) for k in keys))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
