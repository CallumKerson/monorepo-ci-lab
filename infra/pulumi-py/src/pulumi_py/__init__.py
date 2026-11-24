"""Pulumi program that packages the Lambda apps.

The Lambda definitions point into apps/ts-lambda and apps/py-lambda. No
workspace manifest knows about those edges; the monorepo config declares them
(see the root .config/mise.toml, [monorepo.projects."uv:pulumi-py"]).
"""

import re
from dataclasses import dataclass
from pathlib import Path

import pulumi
from py_common import resource_name

REPO_ROOT = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class LambdaSpec:
    component: str
    runtime: str
    source: str  # repo-relative file that must define the handler
    handler: str  # "<module>.<function>", as AWS expects


LAMBDAS = (
    LambdaSpec("ts-lambda", "nodejs24.x", "apps/ts-lambda/src/index.ts", "index.handler"),
    LambdaSpec(
        "py-lambda", "python3.14", "apps/py-lambda/src/py_lambda/handler.py", "handler.handler"
    ),
)

_DEFINITION = {
    ".ts": r"export\s+(?:async\s+)?function\s+{name}\b|export\s+const\s+{name}\b",
    ".py": r"^def\s+{name}\(",
}


def handler_defined(spec: LambdaSpec, root: Path = REPO_ROOT) -> bool:
    path = root / spec.source
    if not path.is_file():
        return False
    function = spec.handler.rsplit(".", 1)[-1]
    pattern = _DEFINITION[path.suffix].format(name=re.escape(function))
    return re.search(pattern, path.read_text(), re.MULTILINE) is not None


class Function(pulumi.CustomResource):
    def __init__(self, name: str, spec: LambdaSpec) -> None:
        super().__init__(
            "aws:lambda/function:Function",
            name,
            {"runtime": spec.runtime, "handler": spec.handler, "code": spec.source, "arn": None},
        )


def deploy(stack: str) -> dict[str, Function]:
    missing = [s.component for s in LAMBDAS if not handler_defined(s)]
    if missing:
        raise ValueError(f"handlers not found for: {', '.join(missing)}")
    return {s.component: Function(resource_name(stack, s.component), s) for s in LAMBDAS}
