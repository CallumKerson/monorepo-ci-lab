from pathlib import Path

import pulumi
import pytest
import shop_infra
from cloudflare_worker.testing import (
    DEPLOYMENT,
    SUBDOMAIN,
    VERSION,
    WORKER,
    declare,
    mock_runtime,
)

ENVIRONMENTS = ["staging", "production"]


@pytest.fixture
def assets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stand-ins for a release's unpacked Worker bundles."""
    (tmp_path / "shop-api").mkdir()
    (tmp_path / "shop-api" / "index.js").write_text('import "./index_bg.wasm";\n')
    (tmp_path / "shop-api" / "index_bg.wasm").write_bytes(b"\0asm")
    (tmp_path / "shop-web" / "assets").mkdir(parents=True)
    (tmp_path / "shop-web" / "index.js").write_text("export default {};\n")
    (tmp_path / "shop-web" / "assets" / "index.html").write_text("<!doctype html>\n")
    monkeypatch.setenv("DEPLOY_ASSETS", str(tmp_path))
    return tmp_path


@pytest.mark.parametrize("environment", ENVIRONMENTS)
def test_deploys_a_version_to_each_of_the_environments_workers(environment, assets):
    recorder = mock_runtime(stack=environment)

    declare(shop_infra.main)

    workers = {f"shop-api-{environment}", f"shop-web-{environment}"}
    assert {v.inputs["workerId"] for v in recorder.of_type(VERSION)} == workers
    deployments = recorder.of_type(DEPLOYMENT)
    assert {d.inputs["scriptName"] for d in deployments} == workers
    assert all(d.inputs["versions"][0]["percentage"] == 100 for d in deployments)


@pytest.mark.parametrize("environment", ENVIRONMENTS)
def test_the_web_worker_reaches_its_own_environments_api(environment, assets):
    recorder = mock_runtime(stack=environment)

    declare(shop_infra.main)

    [web] = [v for v in recorder.of_type(VERSION) if v.inputs["workerId"].startswith("shop-web")]
    assert web.inputs["bindings"] == [
        {"name": "SHOP_API", "type": "service", "service": f"shop-api-{environment}"},
        {"name": "ASSETS", "type": "assets"},
    ]
    assert web.inputs["assets"]["directory"] == str(assets / "shop-web" / "assets")


@pytest.mark.parametrize("environment", ENVIRONMENTS)
def test_exports_the_web_workers_url(environment, assets, monkeypatch):
    exported = {}
    monkeypatch.setattr(pulumi, "export", exported.__setitem__)
    mock_runtime(stack=environment)

    declare(shop_infra.main)

    assert exported == {"url": f"https://shop-web-{environment}.cold-lab-14d9.workers.dev"}


def test_uses_the_account_its_fnox_lease_names(assets):
    recorder = mock_runtime(stack="staging")

    declare(shop_infra.main)

    fnox = (Path(shop_infra.__file__).parents[2] / "fnox.toml").read_text()
    assert all(f'account_id = "{r.inputs["accountId"]}"' in fnox for r in recorder.of_type(VERSION))


def test_declares_no_worker_or_subdomain(assets):
    recorder = mock_runtime(stack="staging")

    declare(shop_infra.main)

    assert not recorder.of_type(WORKER)
    assert not recorder.of_type(SUBDOMAIN)
