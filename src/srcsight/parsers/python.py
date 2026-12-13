"""Python source -> facts, with the standard library's ``ast`` (exact, no dependency).

Imports are recorded as written; ``scan.py`` resolves them to project files once it
knows every module of the project.
"""

from __future__ import annotations

import ast
import re

from ..model import ClientCall, EnvVar, Import, Port, Route, SourceFile, Symbol

HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options"}
ROUTE_DECORATORS = HTTP_METHODS | {"route", "api_route", "websocket"}
CLIENT_MODULES = {"requests", "httpx", "session", "client", "aiohttp"}
_DOTTED = re.compile(r"^[A-Za-z_][\w]*(?:[.:][A-Za-z_][\w]*)+$")
_IDENT = re.compile(r"[A-Za-z_]\w*")
_WORD = re.compile(r"^[A-Za-z_][\w-]{1,60}$")


def _const_str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _template(node: ast.AST | None) -> str | None:
    """A string, or an f-string with its {placeholders} turned into "*"."""
    s = _const_str(node)
    if s is not None:
        return s
    if isinstance(node, ast.JoinedStr):
        out = []
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                out.append(v.value)
            else:
                out.append("*")
        return "".join(out)
    return None


def _dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    if isinstance(node, ast.Call):
        return _dotted(node.func)
    return ""


def _kw(call: ast.Call, name: str) -> ast.AST | None:
    for k in call.keywords:
        if k.arg == name:
            return k.value
    return None


def url_path(url: str) -> str | None:
    """"https://api.x.com/v1/users?id=1" -> "/v1/users"; "/api/x" -> "/api/x"; else None."""
    url = url.strip()
    m = re.match(r"^(?:https?:)?//[^/]+(/[^?#]*)?", url)
    if m:
        return m.group(1) or "/"
    if url.startswith("*/"):  # f"{BASE}/users"
        url = url[1:]
    if url.startswith("/"):
        return re.split(r"[?#]", url, maxsplit=1)[0]
    return None


class _Visitor(ast.NodeVisitor):
    def __init__(self, sf: SourceFile, out: dict):
        self.sf = sf
        self.out = out
        self.used: set[str] = set()
        self.prefixes: dict[str, str] = {}  # router variable -> prefix
        self.settings_classes: set[str] = {"BaseSettings"}
        self.depth = 0  # inside a function: imports there are lazy
        self.optional = False  # inside try/except ImportError
        self.type_only = False  # inside if TYPE_CHECKING

    # --- imports ---
    def _kind(self) -> str:
        if self.type_only:
            return "type"
        if self.optional:
            return "optional"
        if self.depth:
            return "lazy"
        return "static"

    def visit_Import(self, node: ast.Import) -> None:
        for a in node.names:
            self.sf.imports.append(Import(spec=a.name, line=node.lineno, names=["<ns>"], kind=self._kind()))
            self.used.add((a.asname or a.name).split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        spec = "." * node.level + (node.module or "")
        names = [a.name for a in node.names]
        self.sf.imports.append(Import(spec=spec, line=node.lineno, names=names, kind=self._kind()))

    def visit_Try(self, node: ast.Try) -> None:
        catches = any(h.type is None or any(n in ast.unparse(h.type) for n in ("ImportError", "ModuleNotFoundError", "Exception"))
                      for h in node.handlers)
        before = self.optional
        self.optional = before or catches
        for stmt in node.body:
            self.visit(stmt)
        self.optional = before
        for part in (*node.handlers, *node.orelse, *node.finalbody):
            self.visit(part)

    visit_TryStar = visit_Try

    def visit_If(self, node: ast.If) -> None:
        if _dotted(node.test).endswith("TYPE_CHECKING"):
            before = self.type_only
            self.type_only = True
            for stmt in node.body:
                self.visit(stmt)
            self.type_only = before
            for stmt in node.orelse:
                self.visit(stmt)
            self.used.add("TYPE_CHECKING")
        else:
            self.generic_visit(node)

    # --- names ---
    def visit_Name(self, node: ast.Name) -> None:
        if not isinstance(node.ctx, ast.Store):  # `X = 1` defines X, it doesn't use it
            self.used.add(node.id)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        self.used.add(node.attr)
        self.generic_visit(node)

    def visit_Constant(self, node: ast.Constant) -> None:
        # "app.tasks:send_email", "myapp.views.index": frameworks reference code by string.
        if isinstance(node.value, str) and len(node.value) < 200:
            if _DOTTED.match(node.value):
                self.used.update(_IDENT.findall(node.value))
                self.sf.string_refs.append(node.value)
            elif _WORD.match(node.value):  # INSTALLED_APPS = ["rest_framework"]
                self.sf.string_refs.append(node.value)

    # --- calls: routes on Django, env, ports, HTTP clients, dynamic imports ---
    def visit_Call(self, node: ast.Call) -> None:
        name = _dotted(node.func)
        last = name.rsplit(".", 1)[-1]
        line = node.lineno

        if name in ("importlib.import_module", "import_module", "__import__"):
            self.sf.dynamic_imports = True
            mod = _const_str(node.args[0]) if node.args else None
            if mod:
                self.sf.imports.append(Import(spec=mod, line=line, names=["<ns>"], kind="dynamic"))

        # environment variables
        env_name = None
        if last == "getenv" or name.endswith("environ.get") or name.endswith("environ.setdefault") \
                or name.endswith("environ.pop"):
            env_name = _const_str(node.args[0]) if node.args else None
            if env_name and env_name.upper() == "PORT" and len(node.args) > 1:
                default = node.args[1]
                port = default.value if isinstance(default, ast.Constant) else None
                if isinstance(port, str) and port.isdigit():
                    port = int(port)
                if isinstance(port, int):
                    self._port(port, line, f'{name}("PORT", {port!r})')
        elif last in ("config", "env") or name.startswith("env."):
            # python-decouple config("X"), environs/django-environ env("X") / env.str("X")
            env_name = _const_str(node.args[0]) if node.args else None
        if env_name:
            self.out["env_read"].append(EnvVar(env_name, self.sf.path, line))

        # ports: uvicorn.run(app, port=8000), app.run(port=5000), web.run_app(app, port=8080)
        port = _kw(node, "port")
        if isinstance(port, ast.Constant) and isinstance(port.value, int) and not isinstance(port.value, bool):
            self._port(port.value, line, f"{name}(port={port.value})")

        # Django urls: path("users/<int:pk>/", view)
        if last in ("path", "re_path") and self.sf.path.endswith("urls.py") and node.args:
            p = _const_str(node.args[0])
            if p is not None and not (len(node.args) > 1 and _dotted(node.args[1]).endswith("include")):
                self.out["routes"].append(Route("ANY", p, self.sf.path, line, "django"))

        # HTTP clients: requests.get("https://x/api/users"), httpx.post(f"{BASE}/api/x")
        base = name.split(".")[0].lower()
        if last in HTTP_METHODS | {"request"} and base in CLIENT_MODULES and node.args:
            method, arg = last.upper(), node.args[0]
            if last == "request" and len(node.args) > 1:
                method, arg = (_const_str(node.args[0]) or "ANY").upper(), node.args[1]
            t = _template(arg)
            p = url_path(t) if t else None
            if p:
                self.out["client_calls"].append(ClientCall(method, p, self.sf.path, line))

        self.generic_visit(node)

    def _port(self, number: int, line: int, note: str) -> None:
        if 0 < number < 65536:
            self.out["ports"].append(Port(number, "code", self.sf.path, line, note=note))

    def visit_Subscript(self, node: ast.Subscript) -> None:
        if _dotted(node.value).endswith("environ"):
            key = _const_str(node.slice)
            if key:
                self.out["env_read"].append(EnvVar(key, self.sf.path, node.lineno))
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign) -> None:
        # router = APIRouter(prefix="/users") / bp = Blueprint("x", __name__, url_prefix="/x")
        if isinstance(node.value, ast.Call):
            prefix = _const_str(_kw(node.value, "prefix")) or _const_str(_kw(node.value, "url_prefix"))
            if prefix:
                for t in node.targets:
                    if isinstance(t, ast.Name):
                        self.prefixes[t.id] = prefix
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        bases = {_dotted(b).rsplit(".", 1)[-1] for b in node.bases}
        if bases & self.settings_classes:  # pydantic-settings: fields are env vars
            self.settings_classes.add(node.name)
            for stmt in node.body:
                if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                    name = stmt.target.id
                    if not name.startswith("_") and name != "model_config":
                        self.out["env_read"].append(EnvVar(name.upper(), self.sf.path, stmt.lineno))
        self._decorators(node)
        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._decorators(node)
        self.depth += 1
        self.generic_visit(node)
        self.depth -= 1

    visit_AsyncFunctionDef = visit_FunctionDef

    def _decorators(self, node) -> None:
        for d in node.decorator_list:
            if not (isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)):
                continue
            verb = d.func.attr
            if verb not in ROUTE_DECORATORS or not d.args:
                continue
            path = _const_str(d.args[0])
            if path is None or not (path.startswith("/") or path == ""):
                continue
            owner = _dotted(d.func.value)
            path = self.prefixes.get(owner, "") + path
            methods = [verb.upper()]
            framework = "fastapi"
            if verb == "route":
                framework = "flask"
                m = _kw(d, "methods")
                methods = [(_const_str(e) or "").upper() for e in getattr(m, "elts", [])] or ["GET"]
            elif verb == "api_route":
                methods = ["ANY"]
            for method in methods:
                self.out["routes"].append(Route(method, path or "/", self.sf.path, node.lineno, framework))


def parse(sf: SourceFile, source: str, out: dict) -> None:
    """Fill ``sf`` (imports, exports, used names) and append routes, env reads,
    ports and client calls to the lists in ``out``."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError) as e:
        sf.parse_error = f"{type(e).__name__}: {e}"
        return

    v = _Visitor(sf, out)
    v.visit(tree)

    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            kind = "class" if isinstance(stmt, ast.ClassDef) else "function"
            sf.exports.append(Symbol(stmt.name, kind, stmt.lineno, bool(stmt.decorator_list)))
        elif isinstance(stmt, (ast.Assign, ast.AnnAssign)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            for t in targets:
                if isinstance(t, ast.Name):
                    if t.id == "__all__" and isinstance(stmt.value, (ast.List, ast.Tuple)):
                        sf.all_names = [s for e in stmt.value.elts if (s := _const_str(e))]
                    else:
                        sf.exports.append(Symbol(t.id, "variable", stmt.lineno))
        elif isinstance(stmt, ast.If) and _is_main_guard(stmt.test):
            sf.entry, sf.entry_reason = True, 'has `if __name__ == "__main__"`'

    sf.used_names = sorted(v.used)


def _is_main_guard(test: ast.AST) -> bool:
    return (isinstance(test, ast.Compare) and isinstance(test.left, ast.Name)
            and test.left.id == "__name__" and any(_const_str(c) == "__main__" for c in test.comparators))

