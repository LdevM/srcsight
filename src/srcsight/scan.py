"""Folder on disk -> :class:`Project`.

1. List the files (``git ls-files`` when it's a git repository, so .gitignore is
   respected; otherwise a walk that skips the usual dependency/build folders).
2. Parse each one with the parser for its language or kind.
3. Resolve imports to project files, now that every module is known.
4. Mark entry points: files that run without being imported (tests, CLIs,
   framework pages, config files...). They are never reported as orphans.

The scanner only reads files; it never runs code from the project.
"""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

from .model import Import, Project, Route, SourceFile
from .parsers import infra
from .parsers import javascript as js
from .parsers import python as py

LANGUAGES = {
    ".py": "python", ".pyi": "python",
    ".js": "javascript", ".jsx": "javascript", ".mjs": "javascript", ".cjs": "javascript",
    ".ts": "typescript", ".mts": "typescript", ".cts": "typescript", ".tsx": "typescript",
}
JS_EXTS = [".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts", ".d.ts"]
SKIP_DIRS = {
    "node_modules", ".git", ".hg", ".svn", ".venv", "venv", "env", ".env", "dist", "build", "out", ".next",
    ".nuxt", ".output", ".svelte-kit", "coverage", "htmlcov", "__pycache__", ".tox", ".nox", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", "vendor", "site-packages", "target", ".turbo", ".cache", ".parcel-cache",
    "storybook-static", "bower_components", ".yarn", ".pnpm-store", ".idea", ".vscode",
}
MAX_BYTES = 1_000_000
JSON_SKIP = ("package-lock.json", "tsconfig.json", "jsconfig.json", "composer.lock", ".eslintrc.json", "tsconfig.tsbuildinfo")

TEST_PATTERNS = [
    "test_*.py", "*_test.py", "tests.py", "conftest.py", "*.test.*", "*.spec.*", "*.stories.*", "*.story.*",
    "*.e2e.*", "*.cy.*",
]
TEST_DIRS = {"tests", "test", "__tests__", "__mocks__", "e2e", "cypress", "playwright", "spec", "testing",
             "fixtures", "benchmarks", "examples", "example", "docs", "scripts", "bin", "tools", "migrations",
             "alembic", "seeds", "stories", ".storybook", "public", "static"}
ENTRY_STEMS = {"__main__", "manage", "setup", "wsgi", "asgi", "main", "app", "server", "cli", "index", "run",
               "conftest", "noxfile", "fabfile", "tasks", "celery", "gunicorn.conf", "settings", "worker",
               "middleware", "instrumentation", "instrumentation-client", "proxy", "sw", "service-worker", "serviceWorker", "setupTests",
               "vite-env.d", "next-env.d", "env.d", "global.d", "globals.d"}
DJANGO_AUTOLOADED = {"models.py", "admin.py", "apps.py", "signals.py", "urls.py", "views.py", "forms.py",
                     "serializers.py", "tests.py", "context_processors.py", "receivers.py", "checks.py"}
DJANGO_DIRS = {"management", "templatetags", "migrations"}
NEXT_SPECIAL = {"page", "layout", "route", "loading", "error", "not-found", "template", "default",
                "global-error", "opengraph-image", "twitter-image", "icon", "apple-icon", "sitemap", "robots",
                "manifest", "head"}


@dataclass
class ScanOptions:
    exclude: list[str] = field(default_factory=list)  # globs, relative to the root
    entry: list[str] = field(default_factory=list)  # globs of extra entry points


# ---------------------------------------------------------------- listing files


def list_files(root: Path, exclude: list[str]) -> list[str]:
    files: list[str] | None = None
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        if r.returncode == 0:
            files = [f for f in r.stdout.split("\0") if f]
    except (OSError, subprocess.TimeoutExpired):
        files = None
    if files is None:
        files = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.endswith(".egg-info")]
            rel = os.path.relpath(dirpath, root)
            for f in filenames:
                files.append(f if rel == "." else f"{rel}/{f}".replace(os.sep, "/"))
    out = []
    for f in files:
        parts = f.split("/")
        if any(p in SKIP_DIRS or p.endswith(".egg-info") for p in parts[:-1]):
            continue
        if any(fnmatch.fnmatch(f, pat) or fnmatch.fnmatch(f, pat.rstrip("/") + "/*") for pat in exclude):
            continue
        out.append(f)
    return sorted(out)


# ---------------------------------------------------------------- scanning


def scan(path: str | Path, options: ScanOptions | None = None) -> Project:
    options = options or ScanOptions()
    root = Path(path).resolve()
    project = Project(root=root.name or str(root))
    out = {"routes": project.routes, "client_calls": project.client_calls, "ports": project.ports,
           "env_read": project.env_read, "env_defined": project.env_defined, "dependencies": project.dependencies}
    extra_entries: dict[str, str] = {}  # path -> reason
    script_modules: list[str] = []
    commands: list[tuple[str, str]] = []
    project_commands = project.commands
    html_refs: list[tuple[str, str]] = []

    for rel in list_files(root, options.exclude):
        full = root / rel
        try:
            if not full.is_file():
                continue
            size = full.stat().st_size
        except OSError:
            continue
        ext = "".join(PurePosixPath(rel).suffixes[-2:]) if rel.endswith(".d.ts") else PurePosixPath(rel).suffix
        language = LANGUAGES.get(PurePosixPath(rel).suffix)
        kind = infra.kind_of(rel)
        is_json = rel.endswith(".json") and kind is None and not rel.endswith(JSON_SKIP)
        if language is None and kind is None and not is_json and not rel.endswith((".html", ".htm")):
            continue
        if size > MAX_BYTES or rel.endswith((".min.js", ".bundle.js")):
            project.skipped["too big or minified"] = project.skipped.get("too big or minified", 0) + 1
            continue
        try:
            text = full.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            project.skipped["not UTF-8 text"] = project.skipped.get("not UTF-8 text", 0) + 1
            continue

        if language:
            sf = SourceFile(path=rel, language=language, lines=text.count("\n") + 1)
            if language == "python":
                py.parse(sf, text, out)
                sf.string_refs = sorted(set(sf.string_refs))
            else:
                dialect = "tsx" if ext == ".tsx" else language
                js.parse(sf, text, out, dialect)
            project.files.append(sf)
        elif kind == "compose":
            infra.parse_compose(rel, text, out)
        elif kind == "dockerfile":
            infra.parse_dockerfile(rel, text, out)
        elif kind == "env":
            infra.parse_env(rel, text, out)
        elif kind == "prisma":
            infra.parse_prisma(rel, text, out)
        elif kind == "requirements":
            infra.parse_requirements(rel, text, out)
        elif kind == "pyproject":
            info = infra.parse_pyproject(rel, text, out)
            script_modules += info.get("scripts", [])
            project.library = project.library or bool(info.get("library"))
        elif kind == "package.json":
            info = infra.parse_package_json(rel, text, out)
            project.library = project.library or bool(info.get("library"))
            base = PurePosixPath(rel).parent
            for t in info.get("targets", []):
                extra_entries.setdefault(_norm(base / t), "referenced by package.json")
            commands += [(str(base), c) for c in info.get("commands", [])]
            project_commands.extend(info.get("commands", []))
        elif kind == "yaml":
            if "apiVersion" in text and "kind:" in text:
                infra.parse_kubernetes(rel, text, out)
        elif is_json:  # manifest.json (browser extensions), vercel.json, app.json... name the files they load
            base = PurePosixPath(rel).parent
            for ref in re.findall(r'"([^"\s]+\.(?:m|c)?[jt]sx?)"', text):
                if "://" not in ref and not ref.startswith("node_modules"):
                    extra_entries.setdefault(_norm(base / ref.lstrip("/")), f"named in {rel}")
            paths = sorted(set(re.findall(r'"(/[A-Za-z0-9_\-./\[\]:{}]+)"', text)))
            if paths:
                project.config_paths[rel] = paths
        elif rel.endswith((".html", ".htm")):
            for src in re.findall(r"<script[^>]+src=[\"']([^\"']+)[\"']", text, re.I):
                html_refs.append((rel, src))

    resolve_imports(project, root)
    for base, cmd in commands:
        for tok in _command_files(cmd):
            extra_entries.setdefault(_norm(PurePosixPath(base) / tok), "run by a package.json script")
    for html, src in html_refs:
        if "://" not in src:
            base = PurePosixPath(html).parent
            target = src.lstrip("/") if src.startswith("/") else _norm(base / src)
            extra_entries.setdefault(target, f"loaded by {html}")
    mark_entries(project, extra_entries, script_modules, options.entry)
    add_framework_routes(project)
    return project


def _norm(p: PurePosixPath | str) -> str:
    parts: list[str] = []
    for part in PurePosixPath(p).parts:
        if part == "..":
            if parts:
                parts.pop()
        elif part not in (".", ""):
            parts.append(part)
    return "/".join(parts)


def _command_files(cmd: str) -> list[str]:
    try:
        tokens = shlex.split(cmd)
    except ValueError:
        tokens = cmd.split()
    return [t for t in tokens if re.search(r"\.(m|c)?[jt]sx?$|\.py$", t) and not t.startswith("-")]


# ---------------------------------------------------------------- resolving imports


class _PythonIndex:
    def __init__(self, files: list[SourceFile]):
        self.paths = {f.path for f in files if f.language == "python"}
        self.by_module: dict[str, list[str]] = {}
        dirs_with_init = {str(PurePosixPath(p).parent) for p in self.paths if p.endswith("/__init__.py")}
        for f in files:
            if f.language != "python":
                continue
            p = PurePosixPath(f.path)
            parts = list(p.with_suffix("").parts)
            if parts[-1] == "__init__":
                parts = parts[:-1]
            names = set()
            if parts:
                names.add(".".join(parts))  # from the project root
                if parts[0] in ("src", "lib", "python") and len(parts) > 1:
                    names.add(".".join(parts[1:]))
            # from the top of its package chain
            d = p.parent
            top = d
            while str(d) in dirs_with_init:
                top = d.parent
                d = d.parent
            rel = p.relative_to(top) if str(top) != "." else p
            pkg_parts = list(rel.with_suffix("").parts)
            if pkg_parts and pkg_parts[-1] == "__init__":
                pkg_parts = pkg_parts[:-1]
            if pkg_parts:
                names.add(".".join(pkg_parts))
                f.module = ".".join(pkg_parts)
            elif parts:
                f.module = ".".join(parts)
            for n in names:
                self.by_module.setdefault(n, []).append(f.path)

    def lookup(self, module: str, near: str) -> str | None:
        candidates = self.by_module.get(module)
        if not candidates:
            return None
        if len(candidates) == 1:
            return candidates[0]
        # several files claim the name: the one sharing the longest folder prefix with the importer
        return max(candidates, key=lambda c: len(os.path.commonprefix([c, near])))

    def file_for(self, base: str, parts: list[str]) -> str | None:
        stem = "/".join([p for p in [base, *parts] if p])
        for cand in (f"{stem}.py", f"{stem}/__init__.py", f"{stem}.pyi"):
            if cand in self.paths:
                return cand
        return None


def _python_targets(imp: Import, sf: SourceFile, idx: _PythonIndex) -> list[tuple[str, list[str]]]:
    """[(file, names imported from it)] for one import statement."""
    here = str(PurePosixPath(sf.path).parent)
    here = "" if here == "." else here
    spec = imp.spec
    found: list[tuple[str, list[str]]] = []
    if spec.startswith("."):
        level = len(spec) - len(spec.lstrip("."))
        base_parts = here.split("/") if here else []
        if level - 1 > len(base_parts):
            return []
        base = "/".join(base_parts[: len(base_parts) - (level - 1)])
        mod_parts = [p for p in spec.lstrip(".").split(".") if p]
        module_file = idx.file_for(base, mod_parts)
        names_left = []
        for n in imp.names:
            sub = idx.file_for(base, [*mod_parts, n]) if not n.startswith(("*", "<")) else None
            if sub:
                found.append((sub, ["<ns>"]))
            else:
                names_left.append(n)
        if module_file and names_left:
            found.append((module_file, names_left))
        return found

    # absolute: a sibling module first (scripts run from their folder), then the project's modules
    target = idx.file_for(here, spec.split("."))
    if target is None:
        target = idx.lookup(spec, sf.path)
    if target is None:
        return []
    names_left = []
    for n in imp.names:
        sub = idx.lookup(f"{spec}.{n}", sf.path) if not n.startswith(("*", "<")) else None
        if sub and sub != target:
            found.append((sub, ["<ns>"]))
        else:
            names_left.append(n)
    if names_left:
        found.append((target, names_left))
    return found


def _strip_jsonc(text: str) -> str:
    out, i, n, in_str = [], 0, len(text), False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 1
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
            out.append(c)
        elif text.startswith("//", i):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        else:
            out.append(c)
        i += 1
    return re.sub(r",(\s*[}\]])", r"\1", "".join(out))


@dataclass
class _TsConfig:
    dir: str
    base_url: str | None
    paths: dict[str, list[str]]
    exclude: list[str] = field(default_factory=list)
    name: str = "tsconfig.json"

    def excludes(self, path: str) -> bool:
        rel = path[len(self.dir) + 1:] if self.dir else path
        for pat in self.exclude:
            pat = pat.removeprefix("./").rstrip("/")
            if pat in ("node_modules", "**/node_modules"):
                continue
            if fnmatch.fnmatch(rel, pat) or rel.startswith(pat + "/") or fnmatch.fnmatch(rel, pat + "/*"):
                return True
        return False


def _load_tsconfigs(root: Path, dirs: set[str]) -> list[_TsConfig]:
    configs = []
    for d in sorted(dirs):
        for name in ("tsconfig.json", "jsconfig.json"):
            p = root / d / name if d else root / name
            if not p.is_file():
                continue
            try:
                data = json.loads(_strip_jsonc(p.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
            opts = data.get("compilerOptions") or {}
            base = opts.get("baseUrl")
            paths = opts.get("paths") or {}
            exclude = [x for x in data.get("exclude") or [] if isinstance(x, str)]
            configs.append(_TsConfig(d, _norm(PurePosixPath(d) / base) if base else None,
                                     {k: v for k, v in paths.items() if isinstance(v, list)},
                                     exclude, f"{d}/{name}" if d else name))
            break
    return configs


def _js_resolve(stem: str, paths: set[str]) -> str | None:
    stem = _norm(stem)
    if stem in paths and not stem.endswith(".json"):
        return stem
    base = re.sub(r"\.(m|c)?jsx?$", "", stem)  # "./x.js" written in TS means x.ts
    for s in dict.fromkeys([stem, base]):
        for ext in JS_EXTS:
            if s + ext in paths:
                return s + ext
        for ext in JS_EXTS:
            if f"{s}/index{ext}" in paths:
                return f"{s}/index{ext}"
    return None


def _package_name(spec: str) -> str:
    if spec.startswith("node:"):
        return spec
    parts = spec.split("/")
    return "/".join(parts[:2]) if spec.startswith("@") and len(parts) > 1 else parts[0]


def resolve_imports(project: Project, root: Path) -> None:
    idx = _PythonIndex(project.files)
    js_paths = {f.path for f in project.files if f.language != "python"}
    dirs = {""}
    for f in project.files:
        if f.language != "python":
            dirs.update(str(d) for d in PurePosixPath(f.path).parents if str(d) != ".")
    tsconfigs = _load_tsconfigs(root, dirs)

    for sf in project.files:
        resolved: list[Import] = []
        for imp in sf.imports:
            if sf.language == "python":
                targets = _python_targets(imp, sf, idx)
                if targets:
                    for path, names in targets:
                        resolved.append(Import(imp.spec, imp.line, names, path, None, imp.kind, True))
                else:
                    imp.local = imp.spec.startswith(".")
                    imp.package = None if imp.local else imp.spec.split(".")[0]
                    resolved.append(imp)
                continue

            cfg = _nearest_tsconfig(sf.path, tsconfigs)
            if cfg is not None and cfg.excludes(sf.path):
                sf.excluded_by = cfg.name
            spec = imp.spec
            target = None
            if spec.startswith("."):
                imp.local = True
                target = _js_resolve(str(PurePosixPath(sf.path).parent / spec), js_paths)
            elif spec.startswith("/"):
                imp.local = True
                target = _js_resolve(spec.lstrip("/"), js_paths)
            else:
                if cfg is not None:
                    target, aliased = _ts_alias(spec, cfg, js_paths)
                    imp.local = aliased or target is not None
            if target is not None:
                imp.target = target
            elif not imp.local:
                imp.package = _package_name(spec)
            resolved.append(imp)
        sf.imports = resolved


def _nearest_tsconfig(path: str, configs: list[_TsConfig]) -> _TsConfig | None:
    best = None
    for c in configs:
        if c.dir == "" or path.startswith(c.dir + "/"):
            if best is None or len(c.dir) > len(best.dir):
                best = c
    return best


def _ts_alias(spec: str, cfg: _TsConfig, paths: set[str]) -> tuple[str | None, bool]:
    """(resolved file, whether a paths alias matched)."""
    base = cfg.base_url if cfg.base_url is not None else cfg.dir
    for pattern, targets in cfg.paths.items():
        if pattern.endswith("*"):
            prefix = pattern[:-1]
            if not spec.startswith(prefix):
                continue
            rest = spec[len(prefix):]
        elif spec == pattern:
            rest = ""
        else:
            continue
        for t in targets:
            found = _js_resolve(str(PurePosixPath(base or ".") / t.replace("*", rest)), paths)
            if found:
                return found, True
        return None, True
    if cfg.base_url is not None:
        found = _js_resolve(str(PurePosixPath(cfg.base_url) / spec), paths)
        if found:
            return found, False
    return None, False


# ---------------------------------------------------------------- entry points


def entry_reason(sf: SourceFile, uses_django: bool) -> str | None:
    p = PurePosixPath(sf.path)
    name = p.name
    stem = name.split(".")[0] if not name.endswith(".d.ts") else name[: -len(".ts")]
    parts = set(p.parts[:-1])
    if any(fnmatch.fnmatch(name, pat) for pat in TEST_PATTERNS):
        return "test or story file"
    hit = parts & TEST_DIRS
    if hit:
        return f"inside `{sorted(hit)[0]}/`"
    if name.endswith(".d.ts"):
        return "type declarations"
    if re.match(r"^\.?[\w.-]+\.config\.(m|c)?[jt]s$", name) or name.startswith((".eslintrc", ".prettierrc", ".babelrc")):
        return "tool configuration"
    if stem in ENTRY_STEMS or p.with_suffix("").name in ENTRY_STEMS:
        return f"conventional entry point name (`{name}`)"
    if sf.language != "python":
        if {"pages", "routes"} & parts:
            return "file-based routing (pages/, routes/)"
        if "app" in parts and stem in NEXT_SPECIAL:
            return "Next.js app router file"
    if uses_django and (name in DJANGO_AUTOLOADED or parts & DJANGO_DIRS):
        return "loaded by Django"
    return None


def mark_entries(project: Project, extra: dict[str, str], script_modules: list[str], globs: list[str]) -> None:
    uses_django = any(i.package == "django" for f in project.files for i in f.imports) or any(
        d.name.lower() == "django" for d in project.dependencies)
    by_module = {f.module: f for f in project.files if f.module}
    referenced_modules: dict[str, str] = {}
    for spec in script_modules:  # "pkg.cli:main"
        referenced_modules[spec.split(":")[0].strip()] = "a [project.scripts] entry point"
    for f in project.files:  # uvicorn "app.main:app", Django "myapp.urls", Celery "tasks.send"
        for s in f.string_refs:
            if "." not in s and ":" not in s:
                continue
            mod = s.split(":")[0]
            for candidate in (mod, mod.rsplit(".", 1)[0]):
                if candidate in by_module and by_module[candidate] is not f:
                    referenced_modules.setdefault(candidate, f"named in a string in {f.path}")
    named: dict[str, list[str]] = {}  # basename -> files naming it in a string ("preload.js")
    for f in project.files:
        if f.language == "python":
            continue
        for s in f.string_refs:
            named.setdefault(PurePosixPath(s).name, []).append(f.path)

    for f in project.files:
        if f.entry:
            continue
        reason = None
        namers = [n for n in named.get(PurePosixPath(f.path).name, []) if n != f.path and _inside(f.path, n)]
        if any(fnmatch.fnmatch(f.path, g) for g in globs):
            reason = "listed in `entry` in the config"
        elif f.path in extra:
            reason = extra[f.path]
        elif f.module and f.module in referenced_modules:
            reason = referenced_modules[f.module]
        elif namers:
            reason = f"named in a string in {namers[0]}"
        else:
            reason = entry_reason(f, uses_django)
        if reason:
            f.entry, f.entry_reason = True, reason


def _inside(path: str, referrer: str) -> bool:
    """``path`` is in the referrer's folder or below it (where a relative file name could point)."""
    folder = str(PurePosixPath(referrer).parent)
    return folder == "." or path.startswith(folder + "/")


def add_framework_routes(project: Project) -> None:
    """File-based API routes: Next.js pages/api/** and app/**/route.ts."""
    for f in project.files:
        if f.language == "python":
            continue
        p = PurePosixPath(f.path)
        parts = list(p.parts)
        for marker in ("pages", "app"):
            if marker not in parts:
                continue
            i = parts.index(marker)
            rest = parts[i + 1:]
            if marker == "pages" and (not rest or rest[0] != "api"):
                continue
            if marker == "app" and p.with_suffix("").name != "route":
                continue
            segs = rest[:-1] if marker == "app" else [*rest[:-1], p.with_suffix("").name]
            if segs and segs[-1] == "index":
                segs = segs[:-1]
            segs = [s for s in segs if not (s.startswith("(") and s.endswith(")"))]  # route groups
            url = "/" + "/".join("*" if s.startswith("[") else s for s in segs)
            methods = [s.name for s in f.exports if s.name in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}]
            for m in methods or ["ANY"]:
                project.routes.append(Route(m, url, f.path, 1, "next"))
            break
