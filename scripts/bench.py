# /// script
# requires-python = ">=3.14"
# ///
"""Micro-benchmarks for the tool comparisons in docs/REPORT.md.

Each benchmark runs in a fresh clone (the same fixed path every time, as on a
CI runner) so it never touches the working copy, and records the median of
several runs. Results go to results/bench.json.

Benchmarks:
- ts-checker: tsrs vs TypeScript 7's tsc over every TS project.
- vitest: whole affected projects vs `vitest run --changed <base>` for the
  projects scenarios 3 and 4 select, and whether `--changed` still catches a
  runtime break that only a dependent's test sees.
- nextest: one `cargo nextest run -E 'rdeps(=rs-core)'` vs the per-crate mise
  tasks.
- hakari: serde builds when crates are built one at a time, with and without
  a cargo-hakari workspace-hack crate.
- mbx: a Rust build from an empty target dir, plain cargo vs mbx with a warm
  local store.

Usage: uv run scripts/bench.py [--runs N] [--only ts-checker,vitest,...]
"""

import argparse
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TS_PROJECTS = ("libs/ts-core", "libs/ts-ui-kit", "apps/ts-lambda", "apps/ts-cli", "apps/web-ui")
RS_CRATES = ("libs/rs-core", "apps/rs-cli", "apps/rs-tool")


def env_for(checkout: Path, **extra: str) -> dict[str, str]:
    base = {k: v for k, v in os.environ.items() if not k.startswith(("MISE_", "VIRTUAL_ENV"))}
    return (
        base
        | {"MISE_TRUSTED_CONFIG_PATHS": str(checkout), "NO_COLOR": "1", "CARGO_TERM_COLOR": "never"}
        | extra
    )


def sh(
    argv: list[str], cwd: Path, env: dict[str, str], check: bool = True
) -> subprocess.CompletedProcess:
    result = subprocess.run(
        ["mise", "x", "--", *argv], cwd=cwd, env=env, capture_output=True, text=True
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"{' '.join(argv)} in {cwd}:\n{result.stdout[-3000:]}{result.stderr[-3000:]}"
        )
    return result


def timed(fn: Callable[[], object]) -> float:
    start = time.monotonic()
    fn()
    return time.monotonic() - start


def median_of(
    runs: int, fn: Callable[[], object], setup: Callable[[], object] = lambda: None
) -> dict:
    times = []
    for _ in range(runs):
        setup()
        times.append(timed(fn))
    return {"median_s": round(statistics.median(times), 3), "runs_s": [round(t, 3) for t in times]}


def fresh_clone(work: Path) -> Path:
    checkout = work / "checkout"
    if checkout.exists():
        shutil.rmtree(checkout)
    subprocess.run(["git", "clone", "--quiet", str(REPO), str(checkout)], check=True)
    subprocess.run(["mise", "trust", "--quiet", str(checkout)], check=True, capture_output=True)
    return checkout


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def commit_all(cwd: Path, message: str) -> str:
    git(cwd, "add", "--update")
    git(
        cwd,
        "-c",
        "user.name=bench",
        "-c",
        "user.email=bench@invalid",
        "commit",
        "-q",
        "--no-verify",
        "-m",
        message,
    )
    return git(cwd, "rev-parse", "HEAD")


# --- Benchmarks ---------------------------------------------------------------


def bench_ts_checker(work: Path, runs: int) -> dict:
    checkout = fresh_clone(work)
    env = env_for(checkout)
    sh(["pnpm", "install", "--frozen-lockfile", "--prefer-offline"], checkout, env)

    def check_all(checker: str) -> Callable[[], None]:
        def run() -> None:
            for project in TS_PROJECTS:
                sh([checker, "-p", "tsconfig.json"], checkout / project, env)

        return run

    versions = {c: sh([c, "--version"], checkout, env).stdout.strip() for c in ("tsrs", "tsc")}
    return {
        "versions": versions,
        "tsrs": median_of(runs, check_all("tsrs")),
        "tsc": median_of(runs, check_all("tsc")),
    }


# Projects each change affects (scenarios 3 and 4 in scripts/scenarios.py).
VITEST_CASES = {
    "3": ("libs/ts-core", "libs/ts-ui-kit", "apps/ts-lambda", "apps/ts-cli", "apps/web-ui"),
    "4": ("libs/ts-ui-kit", "apps/web-ui"),
}

# A runtime break that only web-ui's test notices (the scenario mutations above
# are type errors, which vitest does not check).
RUNTIME_BREAK = {
    "3": (
        "libs/ts-core/src/index.ts",
        '.replace(/^-|-$/g, "");',
        '.replace(/^-|-$/g, "").toUpperCase();',
    ),
    # web-ui's test counts <section> elements; the kit's own tests read text only.
    "4": (
        "libs/ts-ui-kit/src/index.ts",
        'const el = document.createElement("section");',
        'const el = document.createElement("div");',
    ),
}


def bench_vitest(work: Path, runs: int) -> dict:
    results = {}
    for case, projects in VITEST_CASES.items():
        checkout = fresh_clone(work)
        env = env_for(checkout)
        sh(["pnpm", "install", "--frozen-lockfile", "--prefer-offline"], checkout, env)
        base = git(checkout, "rev-parse", "HEAD")
        path, old, new = RUNTIME_BREAK[case]
        file = checkout / path
        file.write_text(file.read_text().replace(old, new, 1))
        commit_all(checkout, f"runtime break for {case}")

        def run_projects(
            extra: list[str], checkout: Path = checkout, env: dict = env, projects: tuple = projects
        ) -> Callable[[], dict]:
            def run() -> dict:
                return {
                    p: sh(["vitest", "run", *extra], checkout / p, env, check=False).returncode
                    for p in projects
                }

            return run

        whole = run_projects([])()
        changed = run_projects(["--changed", base])()
        results[case] = {
            "projects": list(projects),
            "whole": median_of(runs, run_projects([])) | {"exit_codes": whole},
            "changed": median_of(runs, run_projects(["--changed", base])) | {"exit_codes": changed},
            "break_caught_whole": any(code != 0 for code in whole.values()),
            "break_caught_changed": any(code != 0 for code in changed.values()),
        }
    return results


def bench_nextest(work: Path, runs: int) -> dict:
    checkout = fresh_clone(work)
    env = env_for(checkout, MISE_TASK_CACHE="off")
    sh(["cargo", "build", "--workspace", "--all-targets", "--locked"], checkout, env)
    sh(["cargo", "nextest", "run", "--workspace", "--no-run"], checkout, env)

    def per_crate() -> None:
        for crate in ("libs/rs-core", "apps/rs-cli"):
            sh(["cargo", "nextest", "run", "--locked"], checkout / crate, env)

    def filterset() -> None:
        sh(
            ["cargo", "nextest", "run", "--workspace", "--locked", "-E", "rdeps(=rs-core)"],
            checkout,
            env,
        )

    listed = sh(
        ["cargo", "nextest", "list", "--workspace", "-E", "rdeps(=rs-core)"], checkout, env
    ).stdout
    return {
        "rdeps_binaries": sorted(set(re.findall(r"^(rs-[a-z-]+)", plain(listed), re.MULTILINE))),
        "per_crate_tasks": median_of(runs, per_crate),
        "rdeps_filterset": median_of(runs, filterset),
    }


ANSI = re.compile(r"\x1b\[[0-9;]*m")


def plain(output: str) -> str:
    """Drop colour codes: the root mise.toml sets CARGO_TERM_COLOR=always."""
    return ANSI.sub("", output)


def serde_builds(output: str) -> int:
    """serde and serde_core builds; serde_json depends on serde_core alone."""
    return len(re.findall(r"(?:Compiling|Checking)\s+serde(?:_core)? v", plain(output)))


def bench_hakari(work: Path, runs: int) -> dict:
    def build_each(checkout: Path, env: dict[str, str]) -> dict:
        target = checkout / "target"
        if target.exists():
            shutil.rmtree(target)
        counts = {}
        start = time.monotonic()
        for crate in ("apps/rs-tool", "apps/rs-cli", "libs/rs-core"):
            out = sh(["cargo", "clippy", "--all-targets", "--locked"], checkout / crate, env)
            counts[crate] = serde_builds(out.stderr)
        return {"serde_builds": counts, "seconds": round(time.monotonic() - start, 2)}

    checkout = fresh_clone(work)
    env = env_for(checkout)
    without = build_each(checkout, env)

    sh(["cargo", "install", "--locked", "--quiet", "cargo-hakari@0.9.39"], checkout, env)
    sh(["cargo", "hakari", "init", "libs/workspace-hack", "--yes"], checkout, env)
    sh(["cargo", "hakari", "generate"], checkout, env)
    sh(["cargo", "hakari", "manage-deps", "--yes"], checkout, env)
    with_hakari = build_each(checkout, env)
    return {"without": without, "with": with_hakari}


def bench_mbx(work: Path, runs: int) -> dict:
    checkout = fresh_clone(work)
    store = work / "mbx-store"
    if store.exists():
        shutil.rmtree(store)

    def clean() -> None:
        shutil.rmtree(checkout / "target", ignore_errors=True)

    plain_env = env_for(checkout)
    mbx_env = env_for(checkout, MISE_ENV="mbx", MBX_CACHE_DIR=str(store))
    cmd = ["cargo", "clippy", "--workspace", "--all-targets", "--locked"]
    plain = median_of(runs, lambda: sh(cmd, checkout, plain_env), clean)
    clean()
    sh(cmd, checkout, mbx_env)  # fill the store, as a main run would
    warm = median_of(runs, lambda: sh(cmd, checkout, mbx_env), clean)
    return {"plain_cold_target": plain, "mbx_warm_store_cold_target": warm}


BENCHES = {
    "ts-checker": bench_ts_checker,
    "vitest": bench_vitest,
    "nextest": bench_nextest,
    "hakari": bench_hakari,
    "mbx": bench_mbx,
}


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--work", type=Path, default=Path(os.environ.get("TMPDIR", "/tmp")) / "monorepo-ci-bench"
    )
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--only", default=",".join(BENCHES))
    parser.add_argument("--out", type=Path, default=REPO / "results" / "bench.json")
    args = parser.parse_args(argv)
    args.work.mkdir(parents=True, exist_ok=True)

    existing = json.loads(args.out.read_text()) if args.out.exists() else {}
    for name in args.only.split(","):
        print(f"running {name}", file=sys.stderr)
        existing[name] = BENCHES[name](args.work, args.runs)
        print(json.dumps(existing[name], indent=2), file=sys.stderr)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(existing, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
