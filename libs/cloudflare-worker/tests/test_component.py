from pathlib import Path

import pytest
from cloudflare_worker import WorkerDeployment, service_binding
from cloudflare_worker.testing import DEPLOYMENT, VERSION, Recorder, declare


@pytest.fixture
def api_bundle(tmp_path: Path) -> Path:
    bundle = tmp_path / "api"
    bundle.mkdir()
    (bundle / "index.js").write_text('import wasm from "./index_bg.wasm";\n')
    (bundle / "index_bg.wasm").write_bytes(b"\0asm")
    return bundle


@pytest.fixture
def web_bundle(tmp_path: Path) -> Path:
    bundle = tmp_path / "web"
    (bundle / "assets").mkdir(parents=True)
    (bundle / "index.js").write_text("export default {};\n")
    (bundle / "assets" / "index.html").write_text("<!doctype html>\n")
    return bundle


def test_publishes_a_version_of_the_named_worker_from_the_bundle(recorder: Recorder, api_bundle):
    declare(
        lambda: WorkerDeployment(
            "shop-api-staging",
            account_id="acct",
            bundle=api_bundle,
            compatibility_date="2026-12-01",
        )
    )

    [version] = recorder.of_type(VERSION)
    assert version.inputs["accountId"] == "acct"
    assert version.inputs["workerId"] == "shop-api-staging"
    assert version.inputs["mainModule"] == "index.js"
    assert version.inputs["compatibilityDate"] == "2026-12-01"
    modules = {m["name"]: m for m in version.inputs["modules"]}
    assert modules["index.js"]["contentType"] == "application/javascript+module"
    assert modules["index_bg.wasm"]["contentType"] == "application/wasm"
    assert modules["index_bg.wasm"]["contentFile"] == str(api_bundle / "index_bg.wasm")
    # The provider hashes the file itself, and rejects a hash given to it.
    assert "contentSha256" not in modules["index_bg.wasm"]
    assert "assets" not in version.inputs
    # None, not []: Cloudflare returns none, so [] in state reads as drift.
    assert "bindings" not in version.inputs


def test_deploys_the_version_to_all_traffic(recorder: Recorder, api_bundle):
    declare(
        lambda: WorkerDeployment(
            "shop-api-staging",
            account_id="acct",
            bundle=api_bundle,
            compatibility_date="2026-12-01",
        )
    )

    [deployment] = recorder.of_type(DEPLOYMENT)
    assert deployment.inputs["accountId"] == "acct"
    assert deployment.inputs["scriptName"] == "shop-api-staging"
    assert deployment.inputs["strategy"] == "percentage"
    assert deployment.inputs["versions"] == [
        {"percentage": 100, "versionId": "shop-api-staging-id"}
    ]


def test_serves_a_bundles_assets_through_a_binding(recorder: Recorder, web_bundle):
    declare(
        lambda: WorkerDeployment(
            "shop-web-staging",
            account_id="acct",
            bundle=web_bundle,
            compatibility_date="2026-12-01",
            bindings=[service_binding("SHOP_API", "shop-api-staging")],
        )
    )

    [version] = recorder.of_type(VERSION)
    assert [m["name"] for m in version.inputs["modules"]] == ["index.js"]
    assert version.inputs["assets"]["directory"] == str(web_bundle / "assets")
    # Single-page-application handling would send /api/* to the page, not the
    # Worker, unless run_worker_first named it.
    assert "notFoundHandling" not in version.inputs["assets"].get("config", {})
    assert version.inputs["bindings"] == [
        {"name": "SHOP_API", "type": "service", "service": "shop-api-staging"},
        {"name": "ASSETS", "type": "assets"},
    ]


def test_never_declares_the_worker_or_its_subdomain(recorder: Recorder, web_bundle):
    declare(
        lambda: WorkerDeployment(
            "shop-web-staging",
            account_id="acct",
            bundle=web_bundle,
            compatibility_date="2026-12-01",
        )
    )

    types = {r.type for r in recorder.resources}
    assert types == {"cloudflare-worker:index:WorkerDeployment", VERSION, DEPLOYMENT}


def test_a_bundle_without_a_main_module_fails(recorder: Recorder, tmp_path: Path):
    with pytest.raises(ValueError, match="index.js"):
        WorkerDeployment(
            "shop-api-staging",
            account_id="acct",
            bundle=tmp_path,
            compatibility_date="2026-12-01",
        )
