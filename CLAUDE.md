# srcsight

CLI that reads a codebase (Python, JavaScript/TypeScript, Compose, Dockerfiles, Kubernetes, manifests) and produces
a self-contained interactive HTML graph of file dependencies with each file's blast radius, plus findings: broken
imports, import loops, dead code, uncalled API routes, unused dependencies/env vars and exposed ports.
Sister project of dbsight (`/home/luisneto/dbgraph`, https://github.com/LdevM/dbsight); same conventions.
Planned repo: https://github.com/LdevM/srcsight (not created yet).

## Commands

```bash
.venv/bin/pip install -e ".[dev]"     # setup (venv in .venv)
.venv/bin/pytest -q                   # tests
.venv/bin/ruff check src tests        # lint (config in pyproject.toml, target py310)
.venv/bin/srcsight demo               # sample project with planted problems
.venv/bin/srcsight report .           # srcsight on itself ([tool.srcsight] excludes the demo)
```

## Architecture

Flow: `scan.py` (folder → `Project`, using `parsers/`) → `analysis.analyze()` (→ `Report`) → `render.py`.
Parsers only record facts; rules only read the `Project`. Test rules with tiny folders (`make` fixture in
`tests/conftest.py`), parsers with snippets.

- `model.py`: plain dataclasses; new fields need defaults (JSON round-trip via `Project.from_dict`).
- Import names convention: `"*"` = all names (star import, `export * from`), `"<ns>"` = namespace use
  (`import x`, `import * as ns`, require, dynamic), `"default"`, `"<side-effect>"`.
- Import kinds: static | reexport | require | dynamic | lazy (inside a function) | optional (try/except ImportError) |
  type (type-only). Loops ignore type/lazy/optional/dynamic.
- `scan.entry_reason` / `mark_entries`: entry points are never orphans and their exports are never "unused".
- `static/template.html`: the whole UI (vanilla JS + vendored Cytoscape/fcose). Don't edit `static/vendor/`.
- `demo_project/`: planted problems; `test_demo_findings_are_exactly_the_planted_ones` asserts the exact list.

## Conventions

- **Low false positives beat recall.** Every rule change was validated on real repos (dbsight, Next.js apps,
  Vite apps, Electron). Before adding a rule, run it on real projects and read a sample of its findings.
- Severity = impact, confidence = how sure. Generic rule explanations go in `detail` and are printed once per group.
- Keep `README.md` (EN) and `README.pt-BR.md` in sync: rules table, CLI options, config. Links/images use absolute
  GitHub URLs so they render on PyPI.
- Never read env var values; never commit outputs from real (private) projects.
- Commits end with `Co-Authored-By: Claude ...` (the README discloses AI assistance).
