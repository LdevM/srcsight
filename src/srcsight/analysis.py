"""The dependency graph and the rules.

``analyze(project)`` turns a :class:`Project` into a :class:`Report`: the graph of
which file imports which, the *blast radius* of every file (how many files depend
on it, directly or not) and a list of :class:`Finding` objects.

Every finding has a **severity** (how much it matters) and a **confidence** (how
sure we are: static analysis can't see dynamic imports, framework magic or clients
outside the repository). Adding a rule = writing ``def rule_x(ctx) -> Iterable[Finding]``
and listing it in ``RULES``. See CONTRIBUTING.md.
"""

from __future__ import annotations

import fnmatch
import hashlib
import re
from collections import defaultdict, deque
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from pathlib import PurePosixPath

from .model import Project, SourceFile

SEVERITIES = ("high", "medium", "low", "info")
CONFIDENCES = ("high", "medium", "low")
CODE_EXTS = re.compile(r"(\.(m|c)?[jt]sx?|\.py)$")


@dataclass
class Thresholds:
    """Limits the rules use; ``[thresholds]`` in srcsight.toml overrides them."""

    blast_radius_min_files: int = 10  # high-blast-radius: at least this many files depend on it...
    blast_radius_min_share: float = 0.2  # ...and at least this share of all files
    blast_radius_max_findings: int = 5  # only the top N files are reported


@dataclass
class Ignore:
    """Hide findings of ``rule`` ("*" = every rule) on files matching ``files`` globs
    (None = everywhere); or, with ``ids``, exactly the findings with these ids."""

    rule: str = "*"
    files: list[str] | None = None
    reason: str | None = None
    source: str = "cli"
    ids: list[str] | None = None

    def matches(self, f: Finding) -> bool:
        if self.ids is not None:
            return f.id in self.ids
        if self.rule not in ("*", f.rule):
            return False
        if self.files is None:
            return True
        paths = f.files or ([f.file] if f.file else [])
        return any(fnmatch.fnmatch(p, g) for p in paths for g in self.files)


@dataclass
class Edge:
    source: str  # the file that imports
    target: str  # the file it imports
    names: list[str] = field(default_factory=list)
    line: int = 0
    kind: str = "static"


@dataclass
class Finding:
    rule: str
    severity: str
    title: str
    detail: str
    confidence: str = "high"
    file: str | None = None  # main file (for grouping and the graph)
    line: int = 0
    files: list[str] = field(default_factory=list)  # every file involved (highlighted on the graph)
    subject: str | None = None  # short label in folded lists
    facts: str | None = None  # what's specific to this finding ("imported by 0 files")
    suggestion: str | None = None  # a concrete fix, when there is one
    id: str = ""


@dataclass
class IgnoredFinding:
    finding: Finding
    reason: str | None
    source: str


@dataclass
class Report:
    project: Project
    edges: list[Edge]
    findings: list[Finding]
    metrics: dict[str, dict]  # path -> {fan_in, fan_out, blast}
    thresholds: Thresholds = field(default_factory=Thresholds)
    ignored: list[IgnoredFinding] = field(default_factory=list)
    not_checked: dict[str, str] = field(default_factory=dict)  # rule -> why it couldn't run

    def counts(self) -> dict[str, int]:
        c = dict.fromkeys(SEVERITIES, 0)
        for f in self.findings:
            c[f.severity] += 1
        return c

    def fails(self, level: str) -> bool:
        cut = SEVERITIES.index(level)
        return any(SEVERITIES.index(f.severity) <= cut for f in self.findings)

    def to_dict(self) -> dict:
        return {
            "project": self.project.root,
            "summary": {
                "files": len(self.project.files),
                "edges": len(self.edges),
                "routes": len(self.project.routes),
                "ports": len(self.project.ports),
                "findings": self.counts(),
            },
            "findings": [asdict(f) for f in self.findings],
            "ignored": [{"finding": asdict(i.finding), "reason": i.reason, "source": i.source} for i in self.ignored],
            "not_checked": self.not_checked,
            "metrics": self.metrics,
            "edges": [asdict(e) for e in self.edges],
            "scan": self.project.to_dict(),
        }


# ---------------------------------------------------------------- graph


STRENGTH = ("static", "reexport", "require", "dynamic", "lazy", "optional", "type")


def build_edges(project: Project) -> list[Edge]:
    merged: dict[tuple[str, str], Edge] = {}
    for f in project.files:
        for imp in f.imports:
            if not imp.target or imp.target == f.path:
                continue
            key = (f.path, imp.target)
            e = merged.get(key)
            if e is None:
                merged[key] = Edge(f.path, imp.target, list(imp.names), imp.line, imp.kind)
            else:
                e.names += [n for n in imp.names if n not in e.names]
                if STRENGTH.index(imp.kind) < STRENGTH.index(e.kind):
                    e.kind = imp.kind  # the strongest kind wins
    return list(merged.values())


def dependents(start: str, in_edges: dict[str, list[Edge]]) -> dict[str, int]:
    """Every file that depends on ``start``, directly or not -> its distance (1 = imports it)."""
    seen = {start: 0}
    queue = deque([start])
    while queue:
        cur = queue.popleft()
        for e in in_edges.get(cur, []):
            if e.kind == "type":
                continue
            if e.source not in seen:
                seen[e.source] = seen[cur] + 1
                queue.append(e.source)
    seen.pop(start)
    return seen


def strongly_connected(nodes: Iterable[str], edges: Iterable[Edge]) -> list[list[str]]:
    """Tarjan's algorithm (iterative); only groups of 2+ files."""
    graph: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        graph[e.source].append(e.target)
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    out: list[list[str]] = []
    counter = 0
    for root in nodes:
        if root in index:
            continue
        work = [(root, iter(graph[root]))]
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        while work:
            node, it = work[-1]
            nxt = next(it, None)
            if nxt is not None:
                if nxt not in index:
                    index[nxt] = low[nxt] = counter
                    counter += 1
                    stack.append(nxt)
                    on_stack.add(nxt)
                    work.append((nxt, iter(graph[nxt])))
                elif nxt in on_stack:
                    low[node] = min(low[node], index[nxt])
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                comp = []
                while True:
                    w = stack.pop()
                    on_stack.discard(w)
                    comp.append(w)
                    if w == node:
                        break
                if len(comp) > 1:
                    out.append(sorted(comp))
    return sorted(out, key=lambda c: (-len(c), c))


def _cycle_path(comp: list[str], edges: list[Edge]) -> list[str]:
    """One concrete loop through the group, for the explanation: a -> b -> a."""
    members = set(comp)
    graph = defaultdict(list)
    for e in edges:
        if e.source in members and e.target in members:
            graph[e.source].append(e.target)
    start = comp[0]
    prev = {start: None}
    queue = deque([start])
    while queue:
        cur = queue.popleft()
        for nxt in sorted(graph[cur]):
            if nxt == start:
                path = [cur]
                while prev[path[-1]] is not None:
                    path.append(prev[path[-1]])
                return list(reversed(path)) + [start]
            if nxt not in prev:
                prev[nxt] = cur
                queue.append(nxt)
    return comp + [start]


# ---------------------------------------------------------------- context


class Context:
    def __init__(self, project: Project, edges: list[Edge], thresholds: Thresholds):
        self.project = project
        self.edges = edges
        self.thresholds = thresholds
        self.files = {f.path: f for f in project.files}
        self.out_edges: dict[str, list[Edge]] = defaultdict(list)
        self.in_edges: dict[str, list[Edge]] = defaultdict(list)
        for e in edges:
            self.out_edges[e.source].append(e)
            self.in_edges[e.target].append(e)
        self.blast = {f.path: dependents(f.path, self.in_edges) for f in project.files}
        self.uses_dynamic_imports = any(f.dynamic_imports for f in project.files)
        self.reachable = self._reachable()
        names: dict[str, set[str]] = defaultdict(set)  # name -> files that mention it
        for f in project.files:
            for n in f.used_names:
                names[n].add(f.path)
            for s in f.string_refs:
                for part in re.findall(r"[A-Za-z_]\w*", s):
                    names[part].add(f.path)
        self.mentions = names

    def _reachable(self) -> set[str] | None:
        roots = [f.path for f in self.project.files if f.entry]
        if not roots:
            return None  # no entry point found: we can't tell what's reachable
        seen = set(roots)
        queue = deque(roots)
        while queue:
            cur = queue.popleft()
            for e in self.out_edges.get(cur, []):
                if e.target not in seen:
                    seen.add(e.target)
                    queue.append(e.target)
        return seen

    def importers(self, path: str) -> list[Edge]:
        return self.in_edges.get(path, [])


Rule = Callable[[Context], Iterable[Finding]]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


# ---------------------------------------------------------------- references


def rule_broken_import(ctx: Context) -> Iterable[Finding]:
    local_tops = {f.module.split(".")[0] for f in ctx.project.files
                  if f.module and (f.path.endswith("__init__.py") or "." in f.module)}
    for f in ctx.project.files:
        for imp in f.imports:
            if imp.target or imp.kind == "optional":
                continue
            if f.language == "python":
                broken = imp.spec.startswith(".") or (imp.package in local_tops and "." in imp.spec)
            else:
                ext = PurePosixPath(imp.spec).suffix
                broken = imp.local and (not ext or bool(CODE_EXTS.search(imp.spec)))
            if not broken:
                continue
            detail = ("The import points inside the project, but no file matches it. This fails at runtime "
                      "(or at build time) as soon as this line runs. The file was probably moved, renamed or deleted.")
            severity, confidence = "high", "high" if imp.spec.startswith(".") else "medium"
            if f.excluded_by:  # not compiled: broken, but it can't break the build
                severity, confidence = "low", "medium"
                detail = (f"No file matches it. `{f.excluded_by}` leaves this file out of the build, so it doesn't "
                          "break anything today, but it will the day someone uses the file. Fix the import or delete it.")
            yield Finding(
                rule="broken-import", severity=severity, confidence=confidence,
                file=f.path, line=imp.line, files=[f.path],
                title=f"`{f.path}` imports `{imp.spec}`, which doesn't exist",
                detail=detail, subject=f"{f.path}:{imp.line}", facts=f"`{imp.spec}`",
            )


def rule_circular_import(ctx: Context) -> Iterable[Finding]:
    strong = [e for e in ctx.edges if e.kind in ("static", "reexport", "require")]
    for comp in strongly_connected([f.path for f in ctx.project.files], strong):
        path = _cycle_path(comp, strong)
        loop = " → ".join(f"`{p}`" for p in path)
        python = any(ctx.files[p].language == "python" for p in comp)
        yield Finding(
            rule="circular-import", severity="medium", confidence="high",
            file=comp[0], files=comp,
            title=f"{len(comp)} files import each other in a loop",
            detail=f"{loop}. "
                   + ("In Python this breaks with `ImportError` / partially initialized modules depending on which "
                      "file loads first. " if python else
                      "Bundlers handle it, but values can be `undefined` while the loop is loading. ")
                   + "Loops also mean none of these files can change or be tested in isolation.",
            subject=" → ".join(path), facts=_plural(len(comp), "file"),
            suggestion="Move what both sides need into a third module, or import inside the function that needs it.",
        )


def rule_high_blast_radius(ctx: Context) -> Iterable[Finding]:
    total = len(ctx.project.files)
    t = ctx.thresholds
    need = max(t.blast_radius_min_files, int(total * t.blast_radius_min_share))
    ranked = sorted(((len(d), p) for p, d in ctx.blast.items() if len(d) >= need), reverse=True)
    for n, path in ranked[: t.blast_radius_max_findings]:
        direct = len(ctx.importers(path))
        yield Finding(
            rule="high-blast-radius", severity="info", confidence="high",
            file=path, files=[path],
            title=f"Changing `{path}` can affect {n} files ({round(n * 100 / max(total - 1, 1))}% of the project)",
            detail=f"{_plural(direct, 'file')} import it directly and {n - direct} more depend on it through them. "
                   "Changes here deserve extra review and good tests; if it mixes unrelated things, splitting it "
                   "shrinks the blast radius.",
            subject=path, facts=f"{n} dependents, {direct} direct",
        )


# ---------------------------------------------------------------- dead code


def _confidence(ctx: Context, base: str) -> str:
    if ctx.uses_dynamic_imports or ctx.project.library:
        return "low" if base == "medium" else "medium"
    return base


def rule_orphan_file(ctx: Context) -> Iterable[Finding]:
    for f in ctx.project.files:
        if f.entry or f.path.endswith("__init__.py") or f.parse_error:
            continue
        importers = ctx.importers(f.path)
        if not importers:
            yield Finding(
                rule="orphan-file", severity="low", confidence=_confidence(ctx, "medium"),
                file=f.path, files=[f.path],
                title=f"Nothing imports `{f.path}`",
                detail="No file in the project imports it and it doesn't look like an entry point (test, script, "
                       "framework page, config). It's probably dead code left from an old feature. If something "
                       "loads it by name (plugin, dynamic import), list it under `entry` in srcsight.toml.",
                subject=f.path, facts=_plural(f.lines, "line"),
            )
        elif ctx.reachable is not None and f.path not in ctx.reachable:
            users = sorted({e.source for e in importers})
            yield Finding(
                rule="orphan-file", severity="low", confidence=_confidence(ctx, "medium"),
                file=f.path, files=[f.path, *users],
                title=f"`{f.path}` is only imported by unused files",
                detail=f"Imported by {', '.join(f'`{u}`' for u in users[:5])}"
                       f"{' and others' if len(users) > 5 else ''}, but none of them is reachable from an entry point. "
                       "Removing the unused files would leave this one dead too.",
                subject=f.path, facts=f"imported only by {_plural(len(users), 'unused file')}",
            )


def _python_unused(ctx: Context, f: SourceFile) -> Iterable[tuple]:
    if f.path.endswith("__init__.py"):
        return
    public = set(f.all_names or [])
    own = set(f.used_names)
    star = any("*" in e.names for e in ctx.importers(f.path))
    if star:
        return
    for s in f.exports:
        n = s.name
        if n.startswith("_") or s.decorated or n in public or n in own:
            continue
        if ctx.mentions.get(n, set()) - {f.path}:
            continue
        yield s


def _js_unused(ctx: Context, f: SourceFile) -> Iterable[tuple]:
    imported: set[str] = set()
    namespace_users: list[str] = []
    for e in ctx.importers(f.path):
        # the raw import statements: one file can import another twice (types + a dynamic import)
        for imp in ctx.files[e.source].imports:
            if imp.target != f.path:
                continue
            if imp.kind in ("dynamic", "require") or "*" in imp.names:
                return  # can't tell which names are used
            if "<ns>" in imp.names:
                namespace_users.append(e.source)
            imported.update(imp.names)
    own = set(f.used_names)
    for s in f.exports:
        n = s.name
        if n in imported or n in own or s.kind == "reexport":
            continue
        if any(n in ctx.files[u].used_names for u in namespace_users):
            continue
        yield s


def rule_unused_export(ctx: Context) -> Iterable[Finding]:
    for f in ctx.project.files:
        if f.entry or f.parse_error or not ctx.importers(f.path):
            continue  # entry points export for the outside world; orphan files are reported whole
        unused = _python_unused(ctx, f) if f.language == "python" else _js_unused(ctx, f)
        for s in unused:
            label = "default export" if s.name == "default" else f"`{s.name}`"
            yield Finding(
                rule="unused-export", severity="low", confidence=_confidence(ctx, "medium"),
                file=f.path, line=s.line, files=[f.path],
                title=f"{label} in `{f.path}` is never used",
                detail=("Defined at module level but not referenced anywhere else in the project, nor in its own file."
                        if f.language == "python" else
                        "Exported, but no file imports it and its own file doesn't use it."),
                subject=f"{f.path}:{s.name}", facts=f"{s.kind}, line {s.line}",
            )


# ---------------------------------------------------------------- APIs and integrations

_PARAM = re.compile(r"^(\{.*\}|:.+|<.*>|\[.*\]|\*)$")
INFRA_PATHS = {"/", "/health", "/healthz", "/healthcheck", "/ready", "/readyz", "/live", "/livez", "/ping",
               "/status", "/metrics", "/docs", "/redoc", "/openapi.json", "/swagger", "/favicon.ico", "/robots.txt"}

EXTERNAL_SEGMENTS = {"cron", "crons", "webhook", "webhooks", "callback", "callbacks", "hooks", "jobs", "scheduled"}


def _segments(path: str) -> list[str]:
    segs = [s for s in path.strip().split("/") if s]
    return ["*" if _PARAM.match(s) or "*" in s else s for s in segs]


def _seg_match(call: list[str], route: list[str], aligned: bool = True) -> bool:
    """Route parameters match anything. A dynamic part of the call (`${x}`) matches a literal route
    segment only when both paths have the same length: as a suffix it would match far too much."""
    return len(call) == len(route) and all(
        c == r or r == "*" or (c == "*" and aligned) for c, r in zip(call, route, strict=True))


def route_called(route_segs: list[str], method: str, calls: list[tuple[str, list[str]]]) -> bool:
    """A call matches when the route is a suffix of the call path (unknown mount prefixes, proxies)
    or the call is a suffix of the route (an API base URL kept in a variable)."""
    for m, segs in calls:
        if method != "ANY" and m != "ANY" and m != method:
            continue
        n = min(len(segs), len(route_segs))
        if n == 0:
            continue
        same = len(segs) == len(route_segs)
        if len(segs) >= len(route_segs) and _seg_match(segs[-len(route_segs):], route_segs, same):
            return True
        if len(route_segs) > len(segs) and segs[0] != "*" and _seg_match(segs, route_segs[-len(segs):], False):
            return True
    return False


def rule_uncalled_route(ctx: Context) -> Iterable[Finding]:
    calls = [(c.method, _segments(c.path)) for c in ctx.project.client_calls]
    calls = [(m, s) for m, s in calls if s]
    if not calls:
        return
    # paths written anywhere else (links, redirects, `new Request(url)`), per file
    refs = [(f.path, _segments(p)) for f in ctx.project.files for p in f.path_refs]
    refs += [(src, _segments(p)) for src, paths in ctx.project.config_paths.items() for p in paths]
    for r in ctx.project.routes:
        norm = "/" + "/".join(_segments(r.path))
        if norm.rstrip("/") in INFRA_PATHS or norm in INFRA_PATHS:
            continue
        segs = _segments(r.path)
        if not segs or EXTERNAL_SEGMENTS & {x.lower() for x in segs}:
            continue  # schedulers and third parties call these, not the repository's clients
        if route_called(segs, r.method, calls):
            continue
        if route_called(segs, "ANY", [("ANY", s) for path, s in refs if path != r.file and s]):
            continue
        yield Finding(
            rule="uncalled-route", severity="low", confidence="medium" if r.framework != "django" else "low",
            file=r.file, line=r.line, files=[r.file],
            title=f"`{r.method} {r.path}` is never called by the client code in this repository",
            detail=f"Defined in `{r.file}` ({r.framework}), but none of the {_plural(len(calls), 'HTTP call')} found "
                   "in the code (fetch, axios, requests...) matches it. It may be dead, or used by a client that lives "
                   "elsewhere (mobile app, partner, cron job): if so, ignore it in srcsight.toml.",
            subject=f"{r.method} {r.path}", facts=f"{r.file}:{r.line}",
        )


# distribution name -> what the code imports, when they differ
PY_IMPORT_NAMES = {
    "pillow": ["PIL"], "beautifulsoup4": ["bs4"], "pyyaml": ["yaml"], "python-dateutil": ["dateutil"],
    "scikit-learn": ["sklearn"], "opencv-python": ["cv2"], "opencv-python-headless": ["cv2"],
    "python-dotenv": ["dotenv"], "pyjwt": ["jwt"], "python-jose": ["jose"], "attrs": ["attr", "attrs"],
    "protobuf": ["google"], "mysqlclient": ["MySQLdb"], "pymongo": ["pymongo", "bson", "gridfs"],
    "djangorestframework": ["rest_framework"], "django-cors-headers": ["corsheaders"],
    "django-filter": ["django_filters"], "python-magic": ["magic"], "pyserial": ["serial"],
    "pycryptodome": ["Crypto"], "msgpack-python": ["msgpack"], "typing-extensions": ["typing_extensions"],
    "google-api-python-client": ["googleapiclient"], "discord.py": ["discord"], "pytest-django": ["pytest_django"],
    "sentry-sdk": ["sentry_sdk"], "faiss-cpu": ["faiss"], "ruamel.yaml": ["ruamel"], "psycopg2-binary": ["psycopg2"],
    "psycopg-binary": ["psycopg"], "pydantic-settings": ["pydantic_settings"], "websocket-client": ["websocket"],
}
# used without an import: servers started from the command line, database drivers named in URLs...
PY_IMPLICIT = {
    "uvicorn", "gunicorn", "hypercorn", "daphne", "waitress", "psycopg2", "psycopg2-binary", "psycopg",
    "psycopg-binary", "asyncpg", "pymysql", "mysqlclient", "aiosqlite", "aiomysql", "oracledb", "cx-oracle", "pyodbc",
    "python-multipart", "email-validator", "gevent", "eventlet", "setuptools", "wheel", "pip", "supervisor",
    "honcho", "whitenoise", "alembic", "celery", "flower", "watchfiles", "uvloop", "httptools", "brotli",
    "tzdata", "certifi", "greenlet", "cryptography", "bcrypt", "argon2-cffi", "passlib",
}
NPM_IMPLICIT = {
    "typescript", "tslib", "core-js", "regenerator-runtime", "@babel/runtime", "next", "nuxt", "vite", "sass",
    "postcss", "tailwindcss", "autoprefixer", "prettier", "eslint", "nodemon", "pm2", "concurrently", "cross-env",
    "dotenv", "react-scripts", "webpack", "rollup", "esbuild", "turbo", "@swc/core", "@swc/helpers", "zone.js",
    "react-native", "expo", "electron", "@angular/core", "@angular/platform-browser-dynamic", "tsx", "ts-node",
}

# native plugins (Capacitor, Cordova), type packages and linters are used without an import
NPM_IMPLICIT_PREFIXES = ("@types/", "eslint-", "@eslint/", "@capacitor/", "cordova-", "@tailwindcss/",
                         "prettier-plugin-", "babel-plugin-", "babel-preset-", "@babel/preset-", "postcss-")


def _py_candidates(dist: str) -> set[str]:
    d = dist.lower().split("[")[0]
    out = {d.replace("-", "_").replace(".", "_"), d.split(".")[0].replace("-", "_")}
    out.update(x.lower() for x in PY_IMPORT_NAMES.get(d, []))
    for prefix in ("python-", "py-", "django-", "flask-"):
        if d.startswith(prefix):
            out.add(d[len(prefix):].replace("-", "_"))
    if d.startswith("py") and len(d) > 4:
        out.add(d[2:].replace("-", "_"))
    if d.endswith(("-binary", "-cpu", "-gpu", "-headless")):
        out.add(d.rsplit("-", 1)[0].replace("-", "_"))
    return out


def rule_unused_dependency(ctx: Context) -> Iterable[Finding]:
    py_imported: set[str] = set()
    npm_imported: set[str] = set()
    has_jsx = False
    for f in ctx.project.files:
        if f.language == "python":
            for imp in f.imports:
                if imp.package:
                    py_imported.add(imp.package.lower())
            py_imported.update(s.split(".")[0].lower() for s in f.string_refs)
        else:
            has_jsx = has_jsx or f.path.endswith((".jsx", ".tsx"))
            for imp in f.imports:
                if imp.package:
                    npm_imported.add(imp.package)
    commands = " ".join(ctx.project.commands)
    frameworks = {d.name for d in ctx.project.dependencies if d.ecosystem == "npm"}
    seen: set[tuple[str, str]] = set()
    for d in ctx.project.dependencies:
        if d.dev or (d.ecosystem, d.name.lower()) in seen:
            continue
        seen.add((d.ecosystem, d.name.lower()))
        if d.ecosystem == "python":
            if not any(f.language == "python" for f in ctx.project.files):
                continue
            if d.name.lower() in PY_IMPLICIT or d.name.lower().split("[")[0] in PY_IMPLICIT:
                continue
            if _py_candidates(d.name) & py_imported:
                continue
        else:
            if not any(f.language != "python" for f in ctx.project.files):
                continue
            if d.name in npm_imported or d.name in NPM_IMPLICIT or d.name.startswith(NPM_IMPLICIT_PREFIXES):
                continue
            if any(p.startswith(d.name + "-") for p in npm_imported):  # react-router via react-router-dom
                continue
            if d.name in ("react", "preact") and has_jsx:  # the JSX transform imports it for you
                continue
            if d.name == "react-dom" and frameworks & {"next", "gatsby", "@remix-run/react", "react-router"}:
                continue  # the framework renders with it
            short = d.name.split("/")[-1]
            if re.search(rf"(^|[\s/]){re.escape(short)}(\s|$)", commands):
                continue
        yield Finding(
            rule="unused-dependency", severity="low", confidence="medium",
            file=d.manifest, files=[d.manifest],
            title=f"`{d.name}` is declared in `{d.manifest}` but never imported",
            detail="No file imports it. Unused dependencies make installs slower, images bigger and widen the "
                   "attack surface (every package is code you trust). Some packages are used without an import "
                   "(plugins, CLI tools, database drivers named in a URL): if this is one, ignore it in srcsight.toml.",
            subject=d.name, facts=d.manifest,
        )


ENV_RUNTIME = {
    "PORT", "HOST", "HOSTNAME", "NODE_ENV", "NODE_OPTIONS", "TZ", "LANG", "LC_ALL", "PATH", "HOME", "PYTHONPATH",
    "PYTHONUNBUFFERED", "PYTHONDONTWRITEBYTECODE", "PYTHONHASHSEED", "DEBIAN_FRONTEND", "CI",
    "DJANGO_SETTINGS_MODULE", "FLASK_APP", "FLASK_ENV", "FLASK_DEBUG", "WEB_CONCURRENCY", "GUNICORN_CMD_ARGS",
    "VIRTUAL_ENV", "NEXT_TELEMETRY_DISABLED", "COMPOSE_PROJECT_NAME", "TERM", "USER", "SHELL",
}
ENV_RUNTIME_PREFIXES = ("PIP_", "POETRY_", "NPM_", "YARN_", "PNPM_", "COMPOSE_", "DOCKER_", "UV_", "UVICORN_",
                        "GUNICORN_", "CELERY_", "OTEL_", "AWS_", "GOOGLE_", "AZURE_", "SENTRY_", "VERCEL_",
                        "NETLIFY_", "RENDER_", "RAILWAY_", "FLY_", "HEROKU_", "GITHUB_", "TURBO_")


def rule_unused_env_var(ctx: Context) -> Iterable[Finding]:
    read = {e.name for e in ctx.project.env_read}
    seen: set[str] = set()
    for e in ctx.project.env_defined:
        n = e.name
        if n in seen or n in read or n in ENV_RUNTIME or n.startswith(ENV_RUNTIME_PREFIXES):
            continue
        seen.add(n)
        if ctx.mentions.get(n):  # settings.STRIPE_KEY, env.str("X") patterns we don't model
            continue
        where = sorted({x.file for x in ctx.project.env_defined if x.name == n})
        yield Finding(
            rule="unused-env-var", severity="low", confidence="medium",
            file=where[0], line=e.line, files=where,
            title=f"`{n}` is configured but the code never reads it",
            detail=f"Set in {', '.join(f'`{w}`' for w in where)}, but no code reads it (os.getenv, process.env, "
                   "settings classes, Compose interpolation). It's probably a leftover integration, or a typo "
                   "of the name the code really uses. Stale variables confuse whoever deploys the project.",
            subject=n, facts=", ".join(where),
        )


# ---------------------------------------------------------------- ports

DATA_IMAGES = re.compile(
    r"(^|/)(postgres|postgis|mysql|mariadb|mongo|redis|valkey|keydb|elasticsearch|opensearch|rabbitmq|memcached|"
    r"cassandra|scylla|clickhouse|mssql|neo4j|couchdb|couchbase|influxdb|kafka|zookeeper|nats|etcd|cockroach|"
    r"timescale|questdb|meilisearch|typesense|qdrant|weaviate|minio)", re.I)
DEBUG_PORTS = {9229: "Node.js inspector", 9230: "Node.js inspector", 5678: "Python debugpy",
               5005: "Java debugger (JDWP)", 2345: "Go Delve debugger", 9003: "Xdebug"}
_LOOPBACK = ("127.0.0.1", "localhost", "::1", "[::1]")


def _published(ctx: Context):
    return [p for p in ctx.project.ports if p.source == "compose" and p.host is not None]


def rule_port_conflict(ctx: Context) -> Iterable[Finding]:
    by_key = defaultdict(list)
    for p in _published(ctx):
        by_key[(p.file, p.host)].append(p)
    for (file, host), ports in sorted(by_key.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        services = sorted({p.service for p in ports if p.service})
        if len(services) < 2:
            continue
        binds = {p.bind or "0.0.0.0" for p in ports}
        if len(binds) > 1 and "0.0.0.0" not in binds:
            continue  # different host addresses can share a port
        yield Finding(
            rule="port-conflict", severity="high", confidence="high",
            file=file, line=ports[0].line, files=[file],
            title=f"Host port {host} is published by {len(services)} services: {', '.join(services)}",
            detail="Only one process can listen on a host port, so `docker compose up` fails with "
                   "\"port is already allocated\" for the second service.",
            subject=f"{file}:{host}", facts=", ".join(f"{p.service} → {p.number}" for p in ports),
            suggestion="Give each service its own host port, e.g. `\"3001:8080\"`.",
        )


def rule_exposed_data_port(ctx: Context) -> Iterable[Finding]:
    for p in _published(ctx):
        if not p.image or not DATA_IMAGES.search(p.image) or (p.bind and p.bind in _LOOPBACK):
            continue
        yield Finding(
            rule="exposed-data-port", severity="medium", confidence="high",
            file=p.file, line=p.line, files=[p.file],
            title=f"`{p.service}` ({p.image}) is published on port {p.host} of every network interface",
            detail="Data services rarely need to be reachable from other machines. Publishing the port without a "
                   "host address exposes it to the whole network (and, on a server without a firewall, to the "
                   "internet; Docker's rules bypass ufw). Other containers reach it through the Compose network anyway.",
            subject=f"{p.service}:{p.host}", facts=p.note,
            suggestion=f"Bind it to the loopback: `\"127.0.0.1:{p.host}:{p.number}\"`, or drop `ports:`.",
        )


def rule_exposed_debug_port(ctx: Context) -> Iterable[Finding]:
    for p in _published(ctx):
        what = DEBUG_PORTS.get(p.number) or DEBUG_PORTS.get(p.host or 0)
        if not what or (p.bind and p.bind in _LOOPBACK):
            continue
        yield Finding(
            rule="exposed-debug-port", severity="medium", confidence="medium",
            file=p.file, line=p.line, files=[p.file],
            title=f"`{p.service}` publishes port {p.host}, the usual {what} port",
            detail="A debugger port lets whoever reaches it run arbitrary code in the process. Fine on a laptop, "
                   "dangerous if this file is also used on a shared or public machine.",
            subject=f"{p.service}:{p.host}", facts=p.note,
            suggestion=f"Bind it to the loopback (`\"127.0.0.1:{p.host}:{p.number}\"`) or move it to a "
                       "compose.override.yml used only in development.",
        )


def _under(path: str, folder: str | None) -> bool:
    return folder is not None and (folder == "" or path.startswith(folder.rstrip("/") + "/"))


def rule_port_mismatch(ctx: Context) -> Iterable[Finding]:
    code = [p for p in ctx.project.ports if p.source == "code"]
    folders = {p.context for p in ctx.project.ports if p.source in ("dockerfile", "compose") and p.context is not None}
    for folder in sorted(folders):
        listens = {p.number for p in code if _under(p.file, folder)}
        if not listens:
            continue
        listen_txt = ", ".join(str(n) for n in sorted(listens))
        where = sorted({p.file for p in code if _under(p.file, folder)})
        exposed = [p for p in ctx.project.ports if p.source == "dockerfile" and p.context == folder]
        if exposed and not {p.number for p in exposed} & listens:
            p = exposed[0]
            yield Finding(
                rule="port-mismatch", severity="medium", confidence="medium",
                file=p.file, line=p.line, files=[p.file, *where],
                title=f"`{p.file}` exposes {', '.join(str(x.number) for x in exposed)}, but the code listens on {listen_txt}",
                detail=f"The application in `{folder or '.'}` listens on {listen_txt} ({', '.join(f'`{w}`' for w in where)}). "
                       "`EXPOSE` documents the port the container serves; a wrong one misleads whoever writes the "
                       "Compose file, the Kubernetes Service or the load balancer health check.",
                subject=p.file, facts=f"{p.note} vs {listen_txt}",
                suggestion=f"`EXPOSE {sorted(listens)[0]}`",
            )
        mapped = [p for p in ctx.project.ports if p.source == "compose" and p.context == folder]
        for p in mapped:
            if p.number in listens:
                continue
            yield Finding(
                rule="port-mismatch", severity="medium", confidence="medium",
                file=p.file, line=p.line, files=[p.file, *where],
                title=f"`{p.service}` sends traffic to container port {p.number}, but the code listens on {listen_txt}",
                detail=f"In `{p.file}`, `{p.note}` maps to port {p.number} inside the container, while the code in "
                       f"`{folder or '.'}` listens on {listen_txt}. Requests to that port will be refused.",
                subject=f"{p.service}:{p.number}", facts=f"{p.note} vs {listen_txt}",
            )


# ---------------------------------------------------------------- registry

RULES: list[Rule] = [
    rule_broken_import,
    rule_circular_import,
    rule_high_blast_radius,
    rule_orphan_file,
    rule_unused_export,
    rule_uncalled_route,
    rule_unused_dependency,
    rule_unused_env_var,
    rule_port_conflict,
    rule_exposed_data_port,
    rule_exposed_debug_port,
    rule_port_mismatch,
]


def rule_name(rule: Rule) -> str:
    return rule.__name__.removeprefix("rule_").replace("_", "-")


@dataclass(frozen=True)
class RuleDoc:
    heading: str  # plural, for folded lists
    category: str  # references | dead code | APIs | ports


RULE_DOCS: dict[str, RuleDoc] = {
    "broken-import": RuleDoc("Imports of files that don't exist", "references"),
    "circular-import": RuleDoc("Import loops", "references"),
    "high-blast-radius": RuleDoc("Files with a large blast radius", "references"),
    "orphan-file": RuleDoc("Files nothing imports", "dead code"),
    "unused-export": RuleDoc("Functions, classes and exports never used", "dead code"),
    "uncalled-route": RuleDoc("API routes no client calls", "APIs"),
    "unused-dependency": RuleDoc("Dependencies never imported", "APIs"),
    "unused-env-var": RuleDoc("Environment variables never read", "APIs"),
    "port-conflict": RuleDoc("Host ports published twice", "ports"),
    "exposed-data-port": RuleDoc("Databases published to the network", "ports"),
    "exposed-debug-port": RuleDoc("Debugger ports published", "ports"),
    "port-mismatch": RuleDoc("Ports that don't match the code", "ports"),
}


def _finding_key(f: Finding) -> str:
    return f"{f.rule}|{f.subject or f.file or f.title}"


def assign_ids(findings: list[Finding]) -> None:
    """Stable ids (survive unrelated changes) so a finding can be ignored by id."""
    seen: dict[str, int] = {}
    for f in findings:
        key = _finding_key(f)
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            key += f"#{seen[key]}"
        f.id = hashlib.sha1(key.encode()).hexdigest()[:8]


def not_checked(project: Project) -> dict[str, str]:
    out = {}
    if not project.routes:
        out["uncalled-route"] = "no API routes found (Flask, FastAPI, Django, Express, Next.js)"
    elif not project.client_calls:
        out["uncalled-route"] = "routes found, but no client code calling them in this repository"
    if not project.dependencies:
        out["unused-dependency"] = "no requirements.txt, pyproject.toml or package.json found"
    if not project.env_defined:
        out["unused-env-var"] = "no .env template, Dockerfile ENV or Compose environment found"
    if not any(p.source in ("compose", "dockerfile", "k8s") for p in project.ports):
        for r in ("port-conflict", "exposed-data-port", "exposed-debug-port", "port-mismatch"):
            out[r] = "no Compose file, Dockerfile or Kubernetes manifest found"
    return out


def analyze(project: Project, rules: list[Rule] | None = None, ignore: Iterable[str | Ignore] = (),
            thresholds: Thresholds | None = None) -> Report:
    thresholds = thresholds or Thresholds()
    edges = build_edges(project)
    ctx = Context(project, edges, thresholds)
    findings: list[Finding] = []
    for rule in rules or RULES:
        findings.extend(rule(ctx))
    # stable sort: inside a rule, findings keep the order the rule chose (biggest blast radius first...)
    findings.sort(key=lambda f: (SEVERITIES.index(f.severity), CONFIDENCES.index(f.confidence), f.rule))
    assign_ids(findings)

    ignores = [i if isinstance(i, Ignore) else Ignore(rule=i) for i in ignore]
    kept, ignored = [], []
    for f in findings:
        hit = next((i for i in ignores if i.matches(f)), None)
        if hit:
            ignored.append(IgnoredFinding(f, hit.reason, hit.source))
        else:
            kept.append(f)

    metrics = {
        f.path: {"fan_in": len({e.source for e in ctx.importers(f.path)}),
                 "fan_out": len({e.target for e in ctx.out_edges.get(f.path, [])}),
                 "blast": len(ctx.blast[f.path])}
        for f in project.files
    }
    return Report(project, edges, kept, metrics, thresholds, ignored, not_checked(project))


def impact(report: Report, path: str) -> dict[str, int]:
    """Files affected by a change to ``path`` -> distance (1 = imports it directly)."""
    in_edges: dict[str, list[Edge]] = defaultdict(list)
    for e in report.edges:
        in_edges[e.target].append(e)
    return dependents(path, in_edges)
