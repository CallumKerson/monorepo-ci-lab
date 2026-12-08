"""The shop's Pulumi program: its two Workers in one environment.

The stack is the environment. The API Worker, shop-api-<environment>, runs
the API's bundle; the web Worker, shop-web-<environment>, serves the page as
static assets and forwards /api/* to the API through the SHOP_API service
binding, so the browser sees one origin. Both bundles come from the pinned
shop release, unpacked into $DEPLOY_ASSETS by the pulumi:* task templates.
"""

import os
from pathlib import Path

import pulumi
from cloudflare_worker import WorkerDeployment, service_binding
from cloudflare_worker.setup import lease_account_id

FNOX_CONFIG = Path(__file__).resolve().parents[2] / "fnox.toml"
COMPATIBILITY_DATE = "2026-12-01"


def main() -> None:
    environment = pulumi.get_stack()
    assets = Path(os.environ["DEPLOY_ASSETS"])
    account_id = lease_account_id(FNOX_CONFIG)

    api = f"shop-api-{environment}"
    WorkerDeployment(
        api,
        account_id=account_id,
        bundle=assets / "shop-api",
        compatibility_date=COMPATIBILITY_DATE,
    )
    WorkerDeployment(
        f"shop-web-{environment}",
        account_id=account_id,
        bundle=assets / "shop-web",
        compatibility_date=COMPATIBILITY_DATE,
        bindings=[service_binding("SHOP_API", api)],
    )
