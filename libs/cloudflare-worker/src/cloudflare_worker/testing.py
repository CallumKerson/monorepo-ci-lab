"""Pulumi's mock runtime for tests of programs built on WorkerDeployment.

`mock_runtime` replaces Pulumi's engine with a Recorder for one stack,
`declare` runs a program under it, and the Recorder then lists the resources
the program declared, by type.
"""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pulumi

VERSION = "cloudflare:index/workerVersion:WorkerVersion"
DEPLOYMENT = "cloudflare:index/workersDeployment:WorkersDeployment"
WORKER = "cloudflare:index/worker:Worker"
SUBDOMAIN = "cloudflare:index/workersScriptSubdomain:WorkersScriptSubdomain"


@dataclass(frozen=True)
class Declared:
    type: str
    name: str
    inputs: dict[str, Any]


class Recorder(pulumi.runtime.Mocks):
    """Records every resource a program declares; each one's ID is `<name>-id`."""

    def __init__(self) -> None:
        self.resources: list[Declared] = []

    def new_resource(self, args: pulumi.runtime.MockResourceArgs) -> tuple[str | None, dict]:
        self.resources.append(Declared(args.typ, args.name, dict(args.inputs)))
        return f"{args.name}-id", dict(args.inputs)

    def call(self, args: pulumi.runtime.MockCallArgs) -> tuple[dict, None]:
        return {}, None

    def of_type(self, type_: str) -> list[Declared]:
        return [r for r in self.resources if r.type == type_]


def mock_runtime(stack: str, project: str = "test") -> Recorder:
    """Replace Pulumi's engine with a Recorder, for one stack."""
    # Python 3.14 no longer creates a loop on demand; Pulumi's mocks need one.
    asyncio.set_event_loop(asyncio.new_event_loop())
    recorder = Recorder()
    pulumi.runtime.set_mocks(recorder, project=project, stack=stack, preview=False)
    return recorder


def declare(program: Callable[[], object]) -> None:
    """Run `program` under the mocks and wait until its resources are registered."""
    pulumi.runtime.test(program)()
