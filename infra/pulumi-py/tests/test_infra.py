import asyncio

import pulumi
import pulumi_py
import pytest


class Mocks(pulumi.runtime.Mocks):
    def new_resource(self, args: pulumi.runtime.MockResourceArgs):
        return f"{args.name}-id", {**args.inputs, "arn": f"arn:aws:lambda:::{args.name}"}

    def call(self, args: pulumi.runtime.MockCallArgs):
        return {}


# Python 3.14 no longer creates a loop on demand; Pulumi's mocks need one.
asyncio.set_event_loop(asyncio.new_event_loop())
pulumi.runtime.set_mocks(Mocks(), preview=False)


@pytest.mark.parametrize("spec", pulumi_py.LAMBDAS, ids=lambda s: s.component)
def test_handler_exists_in_app(spec: pulumi_py.LambdaSpec) -> None:
    assert pulumi_py.handler_defined(spec), f"{spec.handler} missing from {spec.source}"


@pulumi.runtime.test
def test_functions_use_stack_prefixed_names():
    functions = pulumi_py.deploy("Dev")
    assert set(functions) == {"ts-lambda", "py-lambda"}
    return functions["ts-lambda"].urn.apply(lambda urn: assert_name(urn, "dev-ts-lambda"))


def assert_name(urn: str, name: str) -> None:
    assert urn.endswith(f"::{name}")
