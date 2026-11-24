import asyncio
from collections.abc import Mapping

import pytest
from py_agent.scheduler import PlanError, Status, Step, plan, run, summary


def const(value: str):
    async def step(_: Mapping[str, str]) -> str:
        return value

    return step


def join(*names: str):
    async def step(inputs: Mapping[str, str]) -> str:
        return "+".join(inputs[n] for n in names)

    return step


def flaky(failures: int):
    calls = {"n": 0}

    async def step(_: Mapping[str, str]) -> str:
        calls["n"] += 1
        if calls["n"] <= failures:
            raise RuntimeError(f"attempt {calls['n']}")
        return "done"

    return step


async def slow(_: Mapping[str, str]) -> str:
    await asyncio.sleep(1)
    return "late"


def go(steps: list[Step], concurrency: int = 4):
    return asyncio.run(run(steps, concurrency))


def test_plan_batches_independent_steps() -> None:
    steps = [
        Step("fetch", const("a")),
        Step("parse", const("b"), needs=("fetch",)),
        Step("lint", const("c"), needs=("fetch",)),
        Step("report", const("d"), needs=("parse", "lint")),
    ]
    assert plan(steps) == [["fetch"], ["lint", "parse"], ["report"]]


@pytest.mark.parametrize(
    ("steps", "message"),
    [
        ([Step("a", const("x")), Step("a", const("y"))], "unique"),
        ([Step("a", const("x"), needs=("b",))], "unknown steps: b"),
        ([Step("a", const("x"), needs=("b",)), Step("b", const("y"), needs=("a",))], "cycle"),
    ],
)
def test_plan_rejects_bad_graphs(steps: list[Step], message: str) -> None:
    with pytest.raises(PlanError, match=message):
        plan(steps)


def test_outputs_flow_downstream() -> None:
    report = go(
        [Step("a", const("x")), Step("b", const("y")), Step("c", join("a", "b"), needs=("a", "b"))]
    )
    assert report.ok
    assert report.outcomes["c"].output == "x+y"
    assert report.order[-1] == "c"


def test_retries_until_success() -> None:
    report = go([Step("a", flaky(2), retries=2)])
    assert report.outcomes["a"].status is Status.OK
    assert report.outcomes["a"].attempts == 3


def test_failure_skips_dependents_but_not_siblings() -> None:
    report = go(
        [
            Step("a", flaky(5), retries=1),
            Step("b", const("fine")),
            Step("c", const("never"), needs=("a",)),
            Step("d", const("also never"), needs=("c",)),
        ]
    )
    statuses = {n: o.status for n, o in report.outcomes.items()}
    assert statuses == {
        "a": Status.FAILED,
        "b": Status.OK,
        "c": Status.SKIPPED,
        "d": Status.SKIPPED,
    }
    assert report.outcomes["a"].error == "RuntimeError: attempt 2"
    assert report.failed() == ["a"]


def test_timeout() -> None:
    report = go([Step("a", slow, timeout=0.01)])
    assert report.outcomes["a"].error == "timed out after 0.01s"


def test_concurrency_limit() -> None:
    running = {"now": 0, "peak": 0}

    async def tracked(_: Mapping[str, str]) -> str:
        running["now"] += 1
        running["peak"] = max(running["peak"], running["now"])
        await asyncio.sleep(0.01)
        running["now"] -= 1
        return ""

    go([Step(f"s{i}", tracked) for i in range(6)], concurrency=2)
    assert running["peak"] == 2


def test_summary() -> None:
    report = go([Step("build", const("x")), Step("ship", flaky(1), needs=("build",))])
    assert (
        summary(report)
        == "build  ok       1x\nship   failed   1x  RuntimeError: attempt 1\nfailed: ship"
    )
