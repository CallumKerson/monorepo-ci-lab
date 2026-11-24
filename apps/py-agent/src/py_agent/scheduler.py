"""Run a graph of steps in dependency order, with retries and a step budget."""

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from graphlib import CycleError, TopologicalSorter

StepFn = Callable[[Mapping[str, str]], Awaitable[str]]


class Status(StrEnum):
    OK = "ok"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class Step:
    name: str
    run: StepFn
    needs: tuple[str, ...] = ()
    retries: int = 0
    timeout: float | None = None


@dataclass
class Outcome:
    status: Status
    output: str = ""
    attempts: int = 0
    error: str = ""


@dataclass
class Report:
    outcomes: dict[str, Outcome] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(o.status is Status.OK for o in self.outcomes.values())

    def failed(self) -> list[str]:
        return [n for n, o in self.outcomes.items() if o.status is Status.FAILED]


class PlanError(ValueError):
    pass


def plan(steps: list[Step]) -> list[list[str]]:
    """Batches of step names; every step in a batch can run at once."""
    names = {s.name for s in steps}
    if len(names) != len(steps):
        raise PlanError("step names must be unique")
    for s in steps:
        missing = set(s.needs) - names
        if missing:
            raise PlanError(f"{s.name} needs unknown steps: {', '.join(sorted(missing))}")
    sorter = TopologicalSorter({s.name: s.needs for s in steps})
    try:
        sorter.prepare()
    except CycleError as error:
        raise PlanError(f"cycle: {' -> '.join(error.args[1])}") from error
    batches: list[list[str]] = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        batches.append(ready)
        sorter.done(*ready)
    return batches


async def _attempt(step: Step, inputs: Mapping[str, str]) -> Outcome:
    error = ""
    for attempt in range(1, step.retries + 2):
        try:
            output = await asyncio.wait_for(step.run(inputs), step.timeout)
        except TimeoutError:
            error = f"timed out after {step.timeout}s"
        except Exception as exc:  # noqa: BLE001 - a step may raise anything
            error = f"{type(exc).__name__}: {exc}"
        else:
            return Outcome(Status.OK, output, attempt)
    return Outcome(Status.FAILED, attempts=step.retries + 1, error=error)


async def run(steps: list[Step], concurrency: int = 4) -> Report:
    """Run every step once its needs succeed; skip steps downstream of a failure."""
    by_name = {s.name: s for s in steps}
    report = Report()
    limit = asyncio.Semaphore(concurrency)

    async def one(name: str) -> None:
        step = by_name[name]
        upstream = [report.outcomes[n] for n in step.needs]
        if any(o.status is not Status.OK for o in upstream):
            report.outcomes[name] = Outcome(
                Status.SKIPPED, error="an upstream step did not succeed"
            )
            return
        inputs = {n: report.outcomes[n].output for n in step.needs}
        async with limit:
            report.outcomes[name] = await _attempt(step, inputs)
        report.order.append(name)

    for batch in plan(steps):
        async with asyncio.TaskGroup() as group:
            for name in batch:
                group.create_task(one(name))
    return report


def summary(report: Report) -> str:
    width = max((len(n) for n in report.outcomes), default=0)
    lines = [
        f"{name:<{width}}  {o.status:<7}  {o.attempts}x  {o.error}".rstrip()
        for name, o in sorted(report.outcomes.items())
    ]
    lines.append("all steps succeeded" if report.ok else f"failed: {', '.join(report.failed())}")
    return "\n".join(lines)


# Measurement marker: harmless change for CI timing.
