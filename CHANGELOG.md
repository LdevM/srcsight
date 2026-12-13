# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-12

First release.

### Added

- `srcsight html`: interactive graph of the project's files, grouped by folder, with the blast radius of each
  file, findings, API routes and ports, in one self-contained HTML file.
- `srcsight report`: findings as text, Markdown or JSON, with `--fail-on` for CI.
- `srcsight impact FILE`: the files a change can affect, by distance.
- `srcsight demo`, `srcsight init`, `srcsight rules`.
- Parsers for Python (ast) and JavaScript / TypeScript / TSX (tree-sitter), Docker Compose, Dockerfiles,
  Kubernetes manifests, `.env` files, requirements.txt, pyproject.toml, package.json and Prisma schemas.
- 12 rules: `broken-import`, `circular-import`, `high-blast-radius`, `orphan-file`, `unused-export`,
  `uncalled-route`, `unused-dependency`, `unused-env-var`, `port-conflict`, `exposed-data-port`,
  `exposed-debug-port`, `port-mismatch`.
- Configuration in `srcsight.toml` or `[tool.srcsight]`: `exclude`, `entry`, `fail_on`, `[thresholds]`, `[[ignore]]`.
