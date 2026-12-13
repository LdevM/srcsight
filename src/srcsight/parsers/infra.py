"""Infrastructure and manifest files -> ports, environment variables, dependencies.

Docker Compose, Dockerfiles, Kubernetes manifests, .env templates,
requirements.txt / pyproject.toml / package.json. Only names and numbers are kept:
values of environment variables are never read into the report.
"""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath

from ..model import Dependency, EnvVar, Port

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib

COMPOSE_NAMES = re.compile(r"^(docker-)?compose(\.[\w-]+)?\.ya?ml$")
DOCKERFILE_NAMES = re.compile(r"^(Dockerfile(\.[\w-]+)?|[\w.-]+\.Dockerfile)$")
ENV_NAMES = re.compile(r"^\.env(\.[\w-]+)?$|^[\w-]+\.env$")
REQ_NAMES = re.compile(r"^requirements([-_.][\w.-]+)?\.(txt|in)$")
DEV_HINT = re.compile(r"dev|test|lint|doc|ci|type", re.I)
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")


def kind_of(path: str) -> str | None:
    name = PurePosixPath(path).name
    if COMPOSE_NAMES.match(name):
        return "compose"
    if DOCKERFILE_NAMES.match(name):
        return "dockerfile"
    if ENV_NAMES.match(name):
        return "env"
    if REQ_NAMES.match(name):
        return "requirements"
    if name == "pyproject.toml":
        return "pyproject"
    if name == "package.json":
        return "package.json"
    if name.endswith(".prisma"):
        return "prisma"
    if name.endswith((".yaml", ".yml")):
        return "yaml"  # maybe Kubernetes, decided after reading
    return None


def _line_of(text: str, needle: str, start: int = 0) -> int:
    i = text.find(needle, start)
    return text.count("\n", 0, i) + 1 if i >= 0 else 0


def _dir(path: str) -> str:
    d = str(PurePosixPath(path).parent)
    return "" if d == "." else d


def _join(base: str, rel: str) -> str:
    parts: list[str] = []
    for p in (PurePosixPath(base) / rel).parts:
        if p == "..":
            if parts:
                parts.pop()
        elif p != ".":
            parts.append(p)
    return "/".join(parts)


def parse_compose(path: str, text: str, out: dict) -> None:
    import yaml

    try:
        data = yaml.safe_load(text) or {}
    except yaml.YAMLError:
        return
    for i, line in enumerate(text.splitlines(), 1):  # ${VAR} interpolation reads the .env file
        for name in re.findall(r"\$\{?([A-Za-z_][A-Za-z0-9_]*)", line):
            out["env_read"].append(EnvVar(name, path, i))
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict):
        return
    for name, svc in services.items():
        if not isinstance(svc, dict):
            continue
        anchor = text.find(f"{name}:")
        image = svc.get("image") if isinstance(svc.get("image"), str) else None
        build = svc.get("build")
        context = None
        if isinstance(build, str):
            context = _join(_dir(path), build)
        elif isinstance(build, dict):
            context = _join(_dir(path), str(build.get("context", ".")))
        for spec in svc.get("ports") or []:
            for port in _compose_port(spec):
                needle = str(spec if not isinstance(spec, dict) else spec.get("published") or spec.get("target"))
                out["ports"].append(Port(
                    number=port["container"], source="compose", file=path,
                    line=_line_of(text, needle, max(anchor, 0)), service=str(name), host=port["host"],
                    bind=port["bind"], image=image, context=context, note=f"ports: {needle}",
                ))
        for spec in svc.get("expose") or []:
            m = re.match(r"^(\d+)", str(spec))
            if m:
                out["ports"].append(Port(int(m.group(1)), "compose", path, _line_of(text, str(spec), max(anchor, 0)),
                                         service=str(name), image=image, context=context, note=f"expose: {spec}"))
        if context is not None:  # our own code runs here: its environment is meant for it
            env = svc.get("environment")
            keys = list(env) if isinstance(env, dict) else [str(e).split("=", 1)[0] for e in env or []]
            for k in keys:
                out["env_defined"].append(EnvVar(str(k), path, _line_of(text, str(k), max(anchor, 0))))


def _compose_port(spec) -> list[dict]:
    """"127.0.0.1:8080:80/tcp" -> [{bind: 127.0.0.1, host: 8080, container: 80}]."""
    if isinstance(spec, dict):
        target = spec.get("target")
        if not isinstance(target, int):
            return []
        published = spec.get("published")
        host = int(str(published).split("-")[0]) if published not in (None, "") else None
        return [{"container": target, "host": host, "bind": spec.get("host_ip")}]
    s = str(spec).split("/")[0]
    parts = s.rsplit(":", 2) if s.count(":") >= 2 and not s.startswith("[") else s.split(":")
    try:
        if len(parts) == 1:
            return [{"container": int(parts[0].split("-")[0]), "host": None, "bind": None}]
        if len(parts) == 2:
            return [{"container": int(parts[1].split("-")[0]), "host": int(parts[0].split("-")[0]), "bind": None}]
        return [{"container": int(parts[2].split("-")[0]), "host": int(parts[1].split("-")[0]), "bind": parts[0]}]
    except ValueError:
        return []


def parse_dockerfile(path: str, text: str, out: dict) -> None:
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        m = re.match(r"^EXPOSE\s+(.+)$", line, re.I)
        if m:
            for tok in m.group(1).split():
                pm = re.match(r"^(\d+)", tok)
                if pm:
                    out["ports"].append(Port(int(pm.group(1)), "dockerfile", path, i, context=_dir(path),
                                             note=f"EXPOSE {tok}"))
        m = re.match(r"^ENV\s+(.+)$", line, re.I)
        if m:
            body = m.group(1)
            pairs = re.findall(r"([A-Za-z_]\w*)=(\S*)", body) or [tuple((body.split(None, 1) + [""])[:2])]
            for key, value in pairs:
                out["env_defined"].append(EnvVar(key, path, i))
                if key.upper() == "PORT" and value.strip("\"'").isdigit():
                    out["ports"].append(Port(int(value.strip("\"'")), "dockerfile", path, i, context=_dir(path),
                                             note=f"ENV PORT={value}"))


def parse_kubernetes(path: str, text: str, out: dict) -> None:
    import yaml

    try:
        docs = [d for d in yaml.safe_load_all(text) if isinstance(d, dict)]
    except yaml.YAMLError:
        return
    for doc in docs:
        if "apiVersion" not in doc or "kind" not in doc:
            continue
        name = (doc.get("metadata") or {}).get("name")
        for key, port in _walk_ports(doc):
            out["ports"].append(Port(port, "k8s", path, _line_of(text, f"{key}: {port}"),
                                     service=f"{doc['kind']}/{name}" if name else doc["kind"], note=f"{key}: {port}"))


def _walk_ports(node):
    if isinstance(node, dict):
        for k, v in node.items():
            if k in ("containerPort", "port", "targetPort", "nodePort") and isinstance(v, int):
                yield k, v
            else:
                yield from _walk_ports(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_ports(v)


def parse_env(path: str, text: str, out: dict) -> None:
    """Variable names from .env files (never their values)."""
    for i, line in enumerate(text.splitlines(), 1):
        m = _ENV_LINE.match(line)
        if m:
            out["env_defined"].append(EnvVar(m.group(1), path, i))


def _req_name(line: str) -> str | None:
    line = line.split("#", 1)[0].strip()
    if not line or line.startswith(("-", "git+", "http")):
        return None
    m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)", line)
    return m.group(1) if m else None


def parse_requirements(path: str, text: str, out: dict) -> None:
    dev = bool(DEV_HINT.search(PurePosixPath(path).name))
    for line in text.splitlines():
        name = _req_name(line)
        if name:
            out["dependencies"].append(Dependency(name, path, "python", dev))


def parse_pyproject(path: str, text: str, out: dict) -> dict:
    """Dependencies, plus the [project.scripts] targets (entry points)."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}
    project = data.get("project") or {}
    for spec in project.get("dependencies") or []:
        if name := _req_name(spec):
            out["dependencies"].append(Dependency(name, path, "python", False))
    for group, specs in (project.get("optional-dependencies") or {}).items():
        for spec in specs:
            if name := _req_name(spec):
                out["dependencies"].append(Dependency(name, path, "python", bool(DEV_HINT.search(group))))
    for specs in (data.get("dependency-groups") or {}).values():
        for spec in specs:
            if isinstance(spec, str) and (name := _req_name(spec)):
                out["dependencies"].append(Dependency(name, path, "python", True))
    poetry = (data.get("tool") or {}).get("poetry") or {}
    for name in poetry.get("dependencies") or {}:
        if name.lower() != "python":
            out["dependencies"].append(Dependency(name, path, "python", False))
    scripts = dict(project.get("scripts") or {})
    scripts.update(project.get("gui-scripts") or {})
    scripts.update(poetry.get("scripts") or {})
    return {"scripts": [str(v) for v in scripts.values()], "library": bool(project.get("name") or poetry.get("name"))}


def parse_package_json(path: str, text: str, out: dict) -> dict:
    """Dependencies, plus the files package.json points at (main, bin, exports, scripts)."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return {}
    if not isinstance(data, dict):
        return {}
    for key, dev in (("dependencies", False), ("devDependencies", True), ("optionalDependencies", False)):
        for name in data.get(key) or {}:
            out["dependencies"].append(Dependency(name, path, "npm", dev))
    targets: list[str] = []
    for key in ("main", "module", "browser", "types", "typings"):
        if isinstance(data.get(key), str):
            targets.append(data[key])
    for v in _strings(data.get("bin")):
        targets.append(v)
    for v in _strings(data.get("exports")):
        targets.append(v)
    commands = [v for v in (data.get("scripts") or {}).values() if isinstance(v, str)]
    library = not data.get("private") and bool(data.get("main") or data.get("exports") or data.get("module"))
    return {"targets": targets, "commands": commands, "library": library}


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for v in node.values():
            yield from _strings(v)
    elif isinstance(node, list):
        for v in node:
            yield from _strings(v)


def parse_prisma(path: str, text: str, out: dict) -> None:
    """Prisma schemas read variables with env("DATABASE_URL")."""
    for i, line in enumerate(text.splitlines(), 1):
        for name in re.findall(r'env\(\s*"([A-Za-z_]\w*)"\s*\)', line):
            out["env_read"].append(EnvVar(name, path, i))
