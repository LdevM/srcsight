"""Plain dataclasses describing a scanned project.

The scanner (``scan.py`` + ``parsers/``) fills a :class:`Project`; the rules in
``analysis.py`` and the renderers only ever read it, so tests can build one by
hand. Every field has a default so JSON snapshots stay loadable when fields are added.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class Import:
    spec: str  # what the code wrote: "./utils", "..models", "react"
    line: int = 0
    # imported names. "default" = the default export, "*" = all of them (star import / export * from),
    # "<ns>" = the module as a namespace (import x, import * as ns, require): its names are used as attributes,
    # "<side-effect>" = imported only to run it (import "./polyfill")
    names: list[str] = field(default_factory=list)
    target: str | None = None  # resolved project file (relative path), None if external or unresolved
    package: str | None = None  # top-level external package name ("react", "requests"), if external
    kind: str = "static"  # static | dynamic | reexport | require | type (type-only) | lazy (inside a function) | optional (try/except ImportError)
    local: bool = False  # the spec points inside the project (relative path or a local module)


@dataclass
class Symbol:
    name: str
    kind: str = "function"  # function | class | variable | type
    line: int = 0
    decorated: bool = False  # Python: has decorators (often registered by a framework)


@dataclass
class Route:
    method: str  # GET, POST, ... or ANY
    path: str  # as written: "/users/{id}", "/users/:id", "users/<int:pk>/"
    file: str = ""
    line: int = 0
    framework: str = ""  # flask, fastapi, django, express...


@dataclass
class ClientCall:
    method: str  # GET, POST... or ANY when unknown (fetch without options)
    path: str  # URL path with dynamic parts replaced by "*": "/api/users/*"
    file: str = ""
    line: int = 0


@dataclass
class Port:
    number: int
    source: str  # code | dockerfile | compose | k8s | env
    file: str = ""
    line: int = 0
    service: str | None = None  # compose service / k8s object name
    host: int | None = None  # compose: port published on the host
    bind: str | None = None  # compose: host address it's bound to ("127.0.0.1"), None = all interfaces
    image: str | None = None  # compose: the service's image ("postgres:17")
    context: str | None = None  # compose: build context (relative dir) / Dockerfile: its dir
    note: str = ""  # how it was found: "EXPOSE 8080", "app.listen(3000)"


@dataclass
class EnvVar:
    name: str
    file: str = ""
    line: int = 0


@dataclass
class Dependency:
    name: str  # as declared: "PyYAML", "@tanstack/react-query"
    manifest: str = ""  # file that declares it
    ecosystem: str = "python"  # python | npm
    dev: bool = False


@dataclass
class SourceFile:
    path: str  # relative to the project root, with "/"
    language: str  # python | javascript | typescript
    lines: int = 0
    module: str | None = None  # Python dotted module name, when known
    imports: list[Import] = field(default_factory=list)
    exports: list[Symbol] = field(default_factory=list)
    used_names: list[str] = field(default_factory=list)  # identifiers/attributes referenced in this file
    dynamic_imports: bool = False  # uses importlib / import(variable): references we can't follow
    entry: bool = False  # an entry point: never reported as orphan
    entry_reason: str | None = None
    parse_error: str | None = None
    all_names: list[str] | None = None  # Python: names listed in __all__
    path_refs: list[str] = field(default_factory=list)  # URL paths written in strings ("/api/x", href="/api/y")
    excluded_by: str | None = None  # the tsconfig.json that leaves this file out of the build
    string_refs: list[str] = field(default_factory=list)  # Python: "pkg.module:attr" strings (uvicorn, Django, Celery)


@dataclass
class Project:
    root: str  # display name of the scanned folder
    files: list[SourceFile] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    client_calls: list[ClientCall] = field(default_factory=list)
    ports: list[Port] = field(default_factory=list)
    env_defined: list[EnvVar] = field(default_factory=list)  # .env.example, compose environment...
    env_read: list[EnvVar] = field(default_factory=list)  # os.getenv("X"), process.env.X...
    dependencies: list[Dependency] = field(default_factory=list)
    skipped: dict[str, int] = field(default_factory=dict)  # reason -> count of files not analyzed
    config_paths: dict[str, list[str]] = field(default_factory=dict)  # URL paths in JSON config (vercel.json crons)
    commands: list[str] = field(default_factory=list)  # package.json scripts (they run binaries of dependencies)
    library: bool = False  # a published package (pyproject [project] / public package.json): its API is used from outside

    def file(self, path: str) -> SourceFile | None:
        for f in self.files:
            if f.path == path:
                return f
        return None

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Project:
        def files(items):
            out = []
            for f in items:
                f = dict(f)
                f["imports"] = [Import(**i) for i in f.get("imports", [])]
                f["exports"] = [Symbol(**s) for s in f.get("exports", [])]
                out.append(SourceFile(**f))
            return out

        return cls(
            root=d["root"],
            files=files(d.get("files", [])),
            routes=[Route(**r) for r in d.get("routes", [])],
            client_calls=[ClientCall(**c) for c in d.get("client_calls", [])],
            ports=[Port(**p) for p in d.get("ports", [])],
            env_defined=[EnvVar(**e) for e in d.get("env_defined", [])],
            env_read=[EnvVar(**e) for e in d.get("env_read", [])],
            dependencies=[Dependency(**x) for x in d.get("dependencies", [])],
            skipped=dict(d.get("skipped", {})),
            library=bool(d.get("library", False)),
            commands=list(d.get("commands", [])),
            config_paths={k: list(v) for k, v in d.get("config_paths", {}).items()},
        )
