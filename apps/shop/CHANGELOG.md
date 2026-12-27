# Changelog

## [shop-v0.4.4](https://github.com/CallumKerson/monorepo-ci-lab/releases/tag/shop-v0.4.4)

### Dependencies

- update dependency pulumi to v3.280.0 ([#356](https://github.com/CallumKerson/monorepo-ci-lab/pull/356))
- update dependency pulumi to v3.282.0 ([#406](https://github.com/CallumKerson/monorepo-ci-lab/pull/406))

## shop [v0.4.3](https://github.com/CallumKerson/monorepo-ci-lab/releases/tag/shop-v0.4.3) (2026-12-11)

### Bug Fixes

- **cloudflare-worker:** Send no bindings for a Worker with none (#303) (8cc6124)


## shop [v0.4.2](https://github.com/CallumKerson/monorepo-ci-lab/releases/tag/shop-v0.4.2) (2026-12-11)

### Bug Fixes

- **pulumi:** Download the release's assets before a drift check (#296) (cb51ab5)


## shop [v0.4.1](https://github.com/CallumKerson/monorepo-ci-lab/releases/tag/shop-v0.4.1) (2026-12-09)

### Bug Fixes

- **pulumi:** Stop forced colour breaking uv export for Pulumi (#259) (a308c72)


## shop [v0.4.0](https://github.com/CallumKerson/monorepo-ci-lab/releases/tag/shop-v0.4.0) (2026-12-09)

### Features

- Build the API and web as Cloudflare Worker bundles (#244) (854c733)
- Deploy the shop with a shared Pulumi Worker library (#246) (f6c1b53)


## shop [v0.3.0](https://github.com/CallumKerson/monorepo-ci-lab/releases/tag/shop-v0.3.0) (2026-12-08)

### Features

- **release:** Release every top-level directory in apps/ (#218) (1d8bcaf)


## shop [v0.2.0](https://github.com/CallumKerson/monorepo-ci-lab/releases/tag/shop-v0.2.0) (2026-12-01)

### Features

- **pages-site:** Add a GitHub Pages site, deployed on release (#129) (35ce140)


## shop-0.1.0 (2026-12-01)

### Features

- Add sample polyglot monorepo with mise tasks and hk checks (26f7bba)
- Add cart pricing to ts-core and a CartTable to ts-ui-kit (#2) (26c4bc2)
- Add summary statistics and a CSV reader to rs-core, with rs-cli --csv (#6) (3246421)
- Add the shop app, a polyglot app group (#44) (e06902e)

### Bug Fixes

- Run the per-project pnpm installs one at a time (cf28cbf)
- Pin the providers' Python and serialise pnpm installs (#34) (f50eb4f)
