# Monorepo CI lab

A polyglot monorepo (Python, TypeScript, Go and Rust) for working out fast,
correct pull request CI with [mise](https://mise.jdx.dev): each pull request
checks only the projects it affects, and mise's task cache restores what has
not changed.

- `libs/`: libraries shared across the repository.
- `apps/`: apps, including `apps/shop`, one app made of a Rust API, two
  TypeScript projects and the Pulumi program that deploys it to Cloudflare
  Workers, and `apps/pages-site`, the
  [GitHub Pages site](https://callumkerson.github.io/monorepo-ci-lab/).
- `environments/`: the released version each app runs in each environment,
  changed by Deploy pull requests.
- `release/` and `deploy/`: the tooling that releases and deploys apps.
- `toolsets/`: each language's tool versions.

Start with [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) for how to run the
checks and add projects, and [docs/REPORT.md](docs/REPORT.md) for what was
measured.
