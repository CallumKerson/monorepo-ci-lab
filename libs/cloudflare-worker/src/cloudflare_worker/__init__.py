"""Deploy Cloudflare Workers with Pulumi.

`WorkerDeployment` publishes a version of an existing Worker from a bundle
and deploys it to all of the Worker's traffic. It refers to the Worker by
name and never declares the Worker itself or its workers.dev subdomain:
`cloudflare-worker-setup` (setup.py) creates the Workers once, and per-Worker
tokens can neither create nor delete one.

A bundle is a directory holding the Worker's main module, `index.js`, the
modules it imports (JavaScript or WebAssembly) beside it, and optionally its
static assets in `assets/`.
"""

from collections.abc import Sequence
from pathlib import Path

import pulumi
import pulumi_cloudflare as cloudflare

MAIN_MODULE = "index.js"
ASSETS_DIR = "assets"
CONTENT_TYPES = {".js": "application/javascript+module", ".wasm": "application/wasm"}


def service_binding(name: str, worker: str) -> cloudflare.WorkerVersionBindingArgs:
    """Bind `name` to another Worker, so this one can call it without a URL."""
    return cloudflare.WorkerVersionBindingArgs(name=name, type="service", service=worker)


class WorkerDeployment(pulumi.ComponentResource):
    """A version of the Worker `name` built from `bundle`, serving all its traffic.

    A bundle with an `assets/` directory serves it as the Worker's static
    assets, through a binding named `assets_binding`.
    """

    def __init__(
        self,
        name: str,
        *,
        account_id: pulumi.Input[str],
        bundle: Path,
        compatibility_date: str,
        bindings: Sequence[cloudflare.WorkerVersionBindingArgs] = (),
        assets_binding: str = "ASSETS",
        opts: pulumi.ResourceOptions | None = None,
    ) -> None:
        if not (bundle / MAIN_MODULE).is_file():
            raise ValueError(f"{bundle} has no {MAIN_MODULE}, the Worker's main module")
        super().__init__("cloudflare-worker:index:WorkerDeployment", name, None, opts)
        child = pulumi.ResourceOptions(parent=self)

        assets = bundle / ASSETS_DIR
        all_bindings = list(bindings)
        if assets.is_dir():
            all_bindings.append(
                cloudflare.WorkerVersionBindingArgs(name=assets_binding, type="assets")
            )

        # Both take the Worker's name, so no lookup of its ID: the provider's
        # schema documents WorkerVersion's worker_id as "ID or name", and
        # WorkersDeployment's script_name as the script's name.
        self.version = cloudflare.WorkerVersion(
            name,
            account_id=account_id,
            worker_id=name,
            main_module=MAIN_MODULE,
            compatibility_date=compatibility_date,
            modules=modules(bundle),
            bindings=all_bindings,
            assets=(
                cloudflare.WorkerVersionAssetsArgs(directory=str(assets))
                if assets.is_dir()
                else None
            ),
            opts=child,
        )
        self.deployment = cloudflare.WorkersDeployment(
            name,
            account_id=account_id,
            script_name=name,
            strategy="percentage",
            versions=[
                cloudflare.WorkersDeploymentVersionArgs(version_id=self.version.id, percentage=100)
            ],
            opts=child,
        )
        self.register_outputs({"version_id": self.version.id})


def modules(bundle: Path) -> list[cloudflare.WorkerVersionModuleArgs]:
    """Every module at the top of the bundle.

    The provider hashes each file itself, so a changed file makes a new version.
    """
    return [
        cloudflare.WorkerVersionModuleArgs(
            name=path.name,
            content_type=CONTENT_TYPES[path.suffix],
            content_file=str(path),
        )
        for path in sorted(bundle.iterdir())
        if path.suffix in CONTENT_TYPES
    ]
