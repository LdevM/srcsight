# Contributing to srcsight

Thanks for helping! Contributions in **English or Portuguese** are welcome:
issues, pull requests and discussions in either language are fine.

## Ways to help

- 🧪 **Run it on your project** and tell us about false positives or things it missed. That feedback is gold.
- 🐛 **Report a bug**: open an issue with the smallest set of files that reproduces it (never send private code).
- 🔍 **Add a rule** (see below). The [roadmap](README.md#roadmap) has ideas.
- 🌐 **Add a language or framework**: Go, Java, PHP, Ruby; more web frameworks for routes (NestJS, Hono, Spring...).
- 🧭 **Teach it an entry point**: a framework convention that loads files by name (so they stop showing up as orphans).
- 🎨 **Improve the interactive page**: UX, accessibility, performance on big repositories.
- 📝 **Docs and translations.**

Issues labeled `good first issue` are a good place to start. For bigger changes,
open an issue first so we can agree on the approach before you invest time.

## Development setup

Requirements: Python 3.10+ and git.

```bash
git clone https://github.com/LdevM/srcsight.git
cd srcsight
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

pytest                  # run the tests
ruff check src tests    # lint
srcsight demo           # see your changes in the browser
srcsight report .       # srcsight on itself
```

## Project layout

```
src/srcsight/
├── model.py          # plain dataclasses: Project, SourceFile, Import, Symbol, Route, Port...
├── scan.py           # folder -> Project: lists files, runs the parsers, resolves imports, marks entry points
├── parsers/
│   ├── python.py     # Python, with the standard library's ast
│   ├── javascript.py # JavaScript / TypeScript / TSX, with tree-sitter
│   └── infra.py      # Compose, Dockerfile, Kubernetes, .env, requirements, pyproject, package.json, Prisma
├── analysis.py       # the dependency graph, blast radius and every rule -> Report
├── config.py         # srcsight.toml / [tool.srcsight]
├── render.py         # Report -> terminal text, Markdown, JSON, HTML
├── cli.py            # the `srcsight` command
├── demo_project/     # sample project with planted problems (used by `srcsight demo` and the tests)
└── static/
    ├── template.html # the interactive page (vanilla JS + Cytoscape.js, no build step)
    └── vendor/       # bundled third-party JS (don't edit by hand)
tests/
├── test_parsers.py   # each parser on small snippets
├── test_scan.py      # import resolution and entry points, on small folders made in tmp_path
├── test_analysis.py  # the rules; the demo project's exact findings
└── test_cli.py       # commands, output formats and config
```

The flow is always **scan → `Project` → `analyze()` → `Report` → render**. Parsers only record
facts (what a file imports, defines, reads); rules only read the `Project`. That's why both are
easy to test with tiny inputs.

## Adding a rule

A rule is a function that receives a `Context` and yields `Finding`s. Example: flag Python files
that call `print(` in a package (a simplistic rule, just to show the shape).

1. **Write the function** in `src/srcsight/analysis.py`:

   ```python
   def rule_debug_print(ctx: Context) -> Iterable[Finding]:
       for f in ctx.project.files:
           if f.language == "python" and not f.entry and "print" in f.used_names:
               yield Finding(
                   rule="debug-print",
                   severity="low",           # high | medium | low | info: how much it matters
                   confidence="medium",      # high | medium | low: how sure we are
                   file=f.path,
                   files=[f.path],           # every file involved (highlighted on the graph)
                   title=f"`{f.path}` calls print()",
                   detail="Say why it matters and what to check, in one or two sentences.",
                   subject=f.path,           # short label in folded lists
                   facts=None,               # what's specific to this finding
                   suggestion=None,          # a concrete fix, when there is one
               )
   ```

   `Context` gives you `ctx.project`, `ctx.files` (path → SourceFile), `ctx.edges`, `ctx.in_edges` /
   `ctx.out_edges`, `ctx.blast` (path → dependents with distances), `ctx.reachable` (files reachable
   from an entry point), `ctx.mentions` (name → files that mention it) and `ctx.thresholds`.
   A limit your rule needs belongs in `Thresholds`: users can then change it in `[thresholds]`
   (also add it to the template in `config.py` and to both READMEs).

2. **Register it** in `RULES` at the bottom of the file, and give it a `RuleDoc` in `RULE_DOCS`
   (a plural heading and its category: references, dead code, APIs or ports).

3. **Test it** in `tests/test_analysis.py` with a small folder (the `make` fixture): one case that
   should fire and one that shouldn't. If the demo project should show it, plant the problem in
   `demo_project/` and update `test_demo_findings_are_exactly_the_planted_ones`.

4. **Document it** in the "What srcsight checks" table of both READMEs.

Guidelines for good rules:

- **Low false positives beat high recall.** A noisy rule gets ignored, and then the useful ones get ignored with it.
  When in doubt, don't report, or lower the confidence.
- **Try it on real projects** before opening the PR, and look at a sample of what it reports.
- Pick the **severity** by impact: *high* = breaks at runtime or startup; *medium* = likely bug or security exposure;
  *low* = cleanup worth doing; *info* = context, not a problem.
- The `detail` should say **why it matters**, not restate the title, and tell the reader what to do if it's a false positive.

## Adding a language or framework

- **A framework's routes or entry points** usually fit in the existing parser (`parsers/python.py`,
  `parsers/javascript.py`) or in `scan.entry_reason`. Add a test with a snippet in `test_parsers.py` / `test_scan.py`.
- **A new language** gets its own module in `parsers/` that fills a `SourceFile` (imports as written, top-level
  definitions, names used) and appends routes, env reads, ports and client calls to `out`. Then teach
  `scan.resolve_imports` how its imports map to files, and register its extensions in `scan.LANGUAGES`.
  Prefer an official tree-sitter grammar published on PyPI (`tree-sitter-<lang>`) as an optional dependency.

## Working on the interactive page

`src/srcsight/static/template.html` is a single file with the CSS, markup and JS. The Python side injects the
vendored libraries and a JSON payload (see `render.html_payload()`). There's no build step: edit, run
`srcsight demo`, reload. Keep it dependency-free and working offline.

To refresh the README screenshots:

```bash
srcsight demo --no-open -o /tmp/demo.html
google-chrome --headless=new --hide-scrollbars --window-size=1600,1000 \
  --virtual-time-budget=8000 --screenshot=docs/images/overview.png file:///tmp/demo.html
# `#file=backend/app/config.py` at the end of the URL opens the page with a file selected
```

## AI-assisted contributions

Using AI tools (Claude, Copilot, ChatGPT...) is fine; the project itself is built with Claude. What we ask is the
same as for any contribution, with a little extra care:

- **You are the author.** Review every line, run the tests, and be ready to explain and maintain the change.
- **Check the claims.** For a new rule, run it on real projects and look for false positives: generated code tends
  to sound confident even when it's wrong.
- **Say so in the PR** when a significant part was generated, and keep the PR focused. Large unreviewed dumps of
  generated code will be closed.

## Pull requests

- One topic per PR; small PRs get reviewed faster.
- `pytest` and `ruff check src tests` must pass (CI runs both, on Python 3.10 to 3.14).
- Add or update tests for behavior changes.
- For UI changes, attach a screenshot or a short GIF.
- Write commit messages in the imperative ("Add NestJS routes"), in English or Portuguese.

## What to expect from a review

- **A first reply within a few days** on new pull requests and issues (a review, a question, or at least
  "thanks, looking at it"). If we miss that, a friendly ping is welcome.
- **CI on your first PR** waits for a maintainer to approve the run (a GitHub rule for first-time contributors).
- **Clear comments**: each one says whether it blocks the merge (`issue (blocking):`) or is just an idea
  (`suggestion (non-blocking):`, `nit:`).
- **Help to finish**: if `main` moved under your PR or only a small fix is missing, we can push it to your branch
  ourselves (keep "Allow edits by maintainers" on); your authorship stays.
- **New rules and severity changes** are agreed in an issue before the code.
- **Credit**: merged contributions are thanked by name in the CHANGELOG and the release notes.

By contributing you agree that your work is licensed under the project's [MIT license](LICENSE),
and to follow our [Code of Conduct](CODE_OF_CONDUCT.md).
