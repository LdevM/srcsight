<div align="center">

# srcsight

**See your codebase as a graph, and find what can break it.**

What each file can break, dead code, API routes nobody calls, forgotten dependencies<br>
and exposed ports, in one interactive page generated from a single command.

[![CI](https://github.com/LdevM/srcsight/actions/workflows/ci.yml/badge.svg)](https://github.com/LdevM/srcsight/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](https://github.com/LdevM/srcsight/blob/main/LICENSE)
![Python](https://img.shields.io/badge/python-3.10%2B-blue)
![Languages](https://img.shields.io/badge/reads-Python%20%C2%B7%20JavaScript%20%C2%B7%20TypeScript-success)

[Português](https://github.com/LdevM/srcsight/blob/main/README.pt-BR.md) · [Quick start](#quick-start) · [What it checks](#what-srcsight-checks) · [Contributing](https://github.com/LdevM/srcsight/blob/main/CONTRIBUTING.md)

<img src="https://raw.githubusercontent.com/LdevM/srcsight/main/docs/images/overview.png" alt="srcsight showing a small FastAPI + React project as a graph of files grouped by folder, with findings listed in the sidebar" width="100%">

</div>

## Why

Codebases grow by accretion. After a while nobody knows which files are still used,
what a change to `config.py` will ripple into, or why the API still has an endpoint
for a screen deleted two years ago. Linters look at one file at a time;
**srcsight looks at how the files fit together**:

- **Blast radius**: click a file and see every file that depends on it, directly or through others. Know what you're about to break before you change it.
- **Broken references and import loops**: imports of files that no longer exist, files that import each other in a circle.
- **Dead code**: files nothing imports, functions and exports nobody uses, whole folders reachable only from other dead files.
- **Unused APIs**: backend routes no client in the repository calls, dependencies never imported, environment variables nobody reads.
- **Exposed ports**: databases published to every network interface, debugger ports, two services fighting for the same port, a Dockerfile `EXPOSE` that doesn't match the port the code listens on.

Every finding says **why it matters** and how sure srcsight is about it (static analysis can't see everything: more on that in [Confidence](#confidence-and-limits)).

## Features

- 🕸️ **Interactive graph** of your files, grouped by folder: zoom, search, color by area, language or blast radius, hide tests.
- 💥 **Blast radius** for every file: who imports it directly, who depends on it two or three steps away.
- 🔍 **12 rules** across references, dead code, APIs and ports ([full list](#what-srcsight-checks)).
- 🧭 **Routes and ports tabs**: every API route (called or not) and every port declared in Compose, Dockerfiles, Kubernetes and code.
- 📄 **One self-contained HTML file**: works offline, no server, easy to attach to a PR.
- 🤖 **CI-ready**: `srcsight report --fail-on high` fails the build on broken imports or port conflicts. Markdown output for PR comments, JSON for scripts.
- ⚙️ **Project config** in `srcsight.toml` or `pyproject.toml`: extra entry points, excludes, thresholds, ignored findings (reports always list what was ignored).
- 🔒 **Read-only and local**: srcsight reads files, never runs your code, never sends anything anywhere. Values of environment variables are never read into the report, only their names.

## Quick start

```bash
pipx install srcsight          # or: pip install srcsight

srcsight demo                  # opens the graph of a sample project with planted problems
```

Then point it at your own project:

```bash
srcsight html path/to/project --open      # the interactive page
srcsight report path/to/project           # the findings in the terminal
srcsight impact src/core/auth.py          # what a change to this file can affect
```

<img src="https://raw.githubusercontent.com/LdevM/srcsight/main/docs/images/blast-radius.png" alt="srcsight with config.py selected: the files that depend on it are highlighted in orange and the side panel says a change can affect 5 files" width="100%">

## Usage

### `srcsight html [PATH]`

Writes `srcsight.html` (change it with `-o`). `--open` opens it in the browser.
In the page: click a file to see its blast radius (orange = depends on it, blue = it imports),
click a finding to highlight the files involved, press `/` to search, `Esc` to clear.

### `srcsight report [PATH]`

```
$ srcsight report
srcsight · shop
21 files · 21 imports between them · 7 API routes · 9 ports
2 high · 4 medium · 18 low · 2 info

HIGH
  Imports of files that don't exist (1)  broken-import
    • `backend/app/routes/orders.py` imports `..services.shipping`, which doesn't exist
  Host ports published twice (1)  port-conflict
    • Host port 3000 is published by 2 services: admin, web
...
```

| Option | |
|---|---|
| `-f, --format text\|markdown\|json` | Markdown renders well as a PR comment; JSON includes the whole scan |
| `-v, --verbose` | explain each finding, show suggestions and ids |
| `--fail-on high\|medium\|low\|info` | exit with code 1 if a finding is this severe or worse |
| `-o FILE` | write to a file |
| `--exclude GLOB` | skip files (repeatable); `.gitignore` is already respected |
| `--ignore RULE` | hide a rule (repeatable) |
| `--config FILE` | use another config file |

### `srcsight impact FILE`

```
$ srcsight impact backend/app/config.py -C path/to/project
Changing backend/app/config.py can affect 5 of 20 other files (25%).

Import it directly (2):
  backend/app/db.py
  backend/app/main.py

2 steps away (3):
  backend/app/legacy_reports.py
  backend/app/routes/orders.py
  backend/app/routes/users.py
```

### Other commands

- `srcsight init`: writes a commented `srcsight.toml`.
- `srcsight rules`: lists the rules.
- `srcsight demo`: the sample project (FastAPI + React + Docker Compose) with 26 planted problems.

### In CI (GitHub Actions)

```yaml
- run: pipx install srcsight
- run: srcsight report --fail-on high
```

To post the findings on the pull request, use `srcsight report -f markdown -o srcsight.md` and a comment action.

## What srcsight checks

| Rule | Severity | What it finds |
|---|---|---|
| **References** | | |
| `broken-import` | high | An import of a project file that doesn't exist (moved, renamed, deleted). Low when the file is excluded from the build by `tsconfig.json`. |
| `circular-import` | medium | Files that import each other in a loop. Type-only imports and imports inside functions don't count. |
| `high-blast-radius` | info | The files most of the project depends on, directly or not: where changes need extra care. |
| **Dead code** | | |
| `orphan-file` | low | A file nothing imports and that isn't an entry point, or one imported only by other dead files. |
| `unused-export` | low | A function, class, constant or export never used anywhere else (or in its own file). |
| **APIs** | | |
| `uncalled-route` | low | A backend route that no client in the repository calls (fetch, axios, requests, links...). Only runs when the repository has client code. |
| `unused-dependency` | low | A runtime dependency in `requirements.txt`, `pyproject.toml` or `package.json` that nothing imports. |
| `unused-env-var` | low | A variable in `.env.example`, a Dockerfile `ENV` or a Compose `environment` that the code never reads. |
| **Ports** | | |
| `port-conflict` | high | Two Compose services publishing the same host port: the second one won't start. |
| `exposed-data-port` | medium | A database, cache or broker published on every network interface instead of `127.0.0.1`. |
| `exposed-debug-port` | medium | A debugger port (Node inspector, debugpy, JDWP, Delve, Xdebug) published. |
| `port-mismatch` | medium | A Dockerfile `EXPOSE` or a Compose mapping that doesn't match the port the code listens on. |

### What it reads

| | |
|---|---|
| **Python** | imports (relative, absolute, `src/` layout, `try/except ImportError`, `if TYPE_CHECKING`), Flask / FastAPI / Django routes, `requests` / `httpx` calls, `os.getenv` / `os.environ` / pydantic-settings, `port=` arguments |
| **JavaScript / TypeScript** | ES modules, CommonJS, dynamic `import()`, `import type`, `tsconfig.json` / `jsconfig.json` paths and `baseUrl`, Express-style and Next.js routes, `fetch` / axios calls, `process.env` / `import.meta.env` / `Deno.env`, `.listen(port)` |
| **Infrastructure** | Docker Compose, Dockerfiles, Kubernetes manifests, `.env` files (names only), Prisma schemas |
| **Entry points** | tests, `if __name__ == "__main__"`, `[project.scripts]`, `package.json` main/bin/exports/scripts, `<script src>` in HTML, Next.js `pages/` and `app/`, Django modules, config files, browser-extension manifests, files named in strings (`"app.main:app"`, `path.join(__dirname, "preload.js")`) |

## Confidence and limits

Static analysis reads the code; it doesn't run it. So every finding has a **confidence**:

- **high**: the code leaves no doubt (a published port, an import of a missing file).
- **medium**: very likely, but something srcsight can't see could prove it wrong (a function called through `getattr`, a route called by a mobile app that lives in another repository).
- **low**: the project uses dynamic imports, or is a published library whose API is used from outside: take these as leads, not verdicts.

Common reasons for a false positive, and the fix:

- A file loaded by name (plugins, `importlib`, a framework convention srcsight doesn't know): add it to `entry` in `srcsight.toml`.
- A route called from outside the repository (mobile app, webhook, partner): ignore it with an `[[ignore]]` entry and write the reason.
- A package used without an import (a CLI tool, a database driver named in a URL): ignore it the same way.

Found a false positive that srcsight should understand by itself? [Open an issue](https://github.com/LdevM/srcsight/issues): that feedback is how the rules get better.

## Configuration (`srcsight.toml`)

`srcsight init` writes this file with every option commented. It can also live under `[tool.srcsight]` in `pyproject.toml`.

```toml
exclude = ["legacy/**"]              # skip these files (.gitignore is already respected)
entry = ["plugins/*.py"]             # files that run without being imported
fail_on = "high"                     # default for `srcsight report`

[thresholds]
blast_radius_min_files = 10          # high-blast-radius: at least this many dependent files...
blast_radius_min_share = 0.2         # ...and this share of the project
blast_radius_max_findings = 5        # report only the top N

[[ignore]]
rule = "uncalled-route"
files = ["backend/app/routes/webhooks.py"]
reason = "Called by Stripe, not by our frontend"

[[ignore]]
ids = ["3f2a9c1b"]                   # one exact finding; ids are shown by `srcsight report -v`
reason = "Kept on purpose"
```

## Privacy

srcsight runs entirely on your machine. It reads source and configuration files, never executes them,
never connects to the network, and never reads the values of environment variables (only their names).
The HTML page has no external requests: the graph library is bundled in the file.

## Roadmap

- More languages: Go, Java/Kotlin, PHP, Ruby (tree-sitter makes each one a contained contribution).
- Link frontend calls to backend routes in the graph (see which screen calls which endpoint).
- `srcsight diff`: what a branch changed in the graph, and the blast radius of a pull request.
- Monorepo workspaces (npm/pnpm/yarn workspaces, uv workspaces).
- Inline suppressions (`# srcsight: ignore[rule]`).
- An MCP server so AI assistants can ask "what does this change affect?".

## Contributing

Contributions in **English or Portuguese** are welcome. See [CONTRIBUTING.md](https://github.com/LdevM/srcsight/blob/main/CONTRIBUTING.md)
for the setup, how to add a rule or a language, and what to expect from a review.
A sister project, [dbsight](https://github.com/LdevM/dbsight), does the same for database schemas.

This project is built with the help of AI (Claude). Every change is reviewed, tested and validated against real codebases.

## License

[MIT](https://github.com/LdevM/srcsight/blob/main/LICENSE)
