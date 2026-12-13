"""JavaScript / TypeScript source -> facts, with tree-sitter.

Handles ES modules (import/export, re-exports, dynamic ``import()``), CommonJS
``require``, Express-style routes, ``fetch``/axios calls, ``process.env`` reads and
``.listen(port)``. Imports are resolved to files later, in ``scan.py``.
"""

from __future__ import annotations

import re
from collections import Counter
from functools import cache

from ..model import ClientCall, EnvVar, Import, Port, Route, SourceFile, Symbol
from .python import url_path

HTTP_METHODS = {"get", "post", "put", "delete", "patch", "head", "options"}
ROUTE_VERBS = HTTP_METHODS | {"all"}
CLIENT_OBJECTS = {"axios", "http", "api", "client", "ky", "$http", "instance", "request", "superagent",
                  "$fetch", "ofetch", "httpclient", "apiclient", "fetcher"}
FETCH_FUNCS = {"fetch", "$fetch", "ofetch", "useFetch", "useSWR"}
NAME_NODES = {"identifier", "property_identifier", "type_identifier", "shorthand_property_identifier",
              "shorthand_property_identifier_pattern"}
_FILE_NAME = re.compile(r"^[\w./@-]*\.(m|c)?[jt]sx?$")
DECLARATIONS = {
    "function_declaration": "function", "generator_function_declaration": "function",
    "class_declaration": "class", "abstract_class_declaration": "class",
    "type_alias_declaration": "type", "interface_declaration": "type", "enum_declaration": "type",
}


@cache
def _parser(kind: str):
    import tree_sitter as ts

    if kind == "javascript":
        import tree_sitter_javascript as lang

        language = ts.Language(lang.language())
    else:
        import tree_sitter_typescript as lang

        language = ts.Language(lang.language_tsx() if kind == "tsx" else lang.language_typescript())
    return ts.Parser(language)


def _text(node, src: bytes) -> str:
    return src[node.start_byte:node.end_byte].decode("utf-8", "replace")


def _string(node, src: bytes) -> str | None:
    """Value of a string literal, or of a template literal with ${...} turned into "*"."""
    if node is None:
        return None
    if node.type == "string":
        return _text(node, src)[1:-1]
    if node.type == "template_string":
        out = []
        for c in node.children:
            if c.type == "template_substitution":
                out.append("*")
            elif c.type == "string_fragment":
                out.append(_text(c, src))
        return "".join(out)
    if node.type == "binary_expression":  # "/api/users/" + id
        left = _string(node.child_by_field_name("left"), src)
        if left is not None:
            right = _string(node.child_by_field_name("right"), src)
            return left + (right if right is not None else "*")
    return None


def _args(call) -> list:
    args = call.child_by_field_name("arguments")
    if args is None:
        return []
    return [c for c in args.named_children if c.type != "comment"]


def _object_name(member, src: bytes) -> str:
    obj = member.child_by_field_name("object")
    if obj is None:
        return ""
    if obj.type == "member_expression":  # this.http.get / api.v1.get -> "http" / "v1"
        prop = obj.child_by_field_name("property")
        return _text(prop, src) if prop is not None else ""
    return _text(obj, src)


def _method_from_options(node, src: bytes) -> str:
    """fetch(url, { method: "POST" }) -> "POST"."""
    if node is None or node.type != "object":
        return "GET"
    for pair in node.named_children:
        if pair.type == "pair" and _text(pair.child_by_field_name("key"), src).strip("'\"") == "method":
            return (_string(pair.child_by_field_name("value"), src) or "ANY").upper()
    return "GET"


def _is_router(obj: str) -> bool:
    o = obj.lower()
    return o in {"app", "server", "fastify", "r", "routes", "hono"} or o.endswith(("router", "app"))


def _is_client(obj: str) -> bool:
    o = obj.lower()
    return o in CLIENT_OBJECTS or o.endswith(("api", "client", "http"))


def parse(sf: SourceFile, source: str, out: dict, dialect: str = "javascript") -> None:
    """``dialect``: javascript, typescript or tsx."""
    src = source.encode("utf-8", "replace")
    tree = _parser(dialect).parse(src)
    if tree.root_node.has_error and not tree.root_node.children:
        sf.parse_error = "could not parse"
        return

    counts: Counter[str] = Counter()
    paths: set[str] = set()
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        t = node.type
        if t in NAME_NODES:
            counts[_text(node, src)] += 1
        elif t == "import_statement":
            _import(sf, node, src)
        elif t == "export_statement":
            _export(sf, node, src)
        elif t == "call_expression":
            _call(sf, node, src, out)
        elif t in ("string", "template_string") and node.parent is not None and node.parent.type not in (
                "import_statement", "export_statement"):
            value = _string(node, src)
            if value and value[:1] in "/h" and " " not in value:
                p = url_path(value)
                if p and p != "/":
                    paths.add(p)
            if t == "string":
                frag = value or ""
                if _FILE_NAME.search(frag):
                    sf.string_refs.append(frag)
        elif t == "string_fragment" and _FILE_NAME.search(_text(node, src)):
            sf.string_refs.append(_text(node, src))
        elif t == "member_expression":
            _env_member(sf, node, src, out)
        elif t == "subscript_expression":  # process.env["X"]
            obj = node.child_by_field_name("object")
            if obj is not None and _text(obj, src) in ("process.env", "import.meta.env"):
                key = _string(node.child_by_field_name("index"), src)
                if key:
                    out["env_read"].append(EnvVar(key, sf.path, node.start_point[0] + 1))
        elif t == "binary_expression":  # process.env.PORT || 3000
            left, right = node.child_by_field_name("left"), node.child_by_field_name("right")
            if (left is not None and right is not None and right.type == "number"
                    and _text(left, src) in ("process.env.PORT", "import.meta.env.PORT")):
                _port(sf, out, _text(right, src), node, f"{_text(left, src)} || {_text(right, src)}")
        stack.extend(reversed(node.children))

    # A name is used in its own file when it appears more than once (the first is its definition).
    sf.string_refs = sorted(set(sf.string_refs))
    sf.path_refs = sorted(paths)
    own = {s.name for s in sf.exports}
    sf.used_names = sorted(n for n, c in counts.items() if n not in own or c > 1)


def _import(sf: SourceFile, node, src: bytes) -> None:
    source = _string(node.child_by_field_name("source"), src)
    if source is None:
        return
    names: list[str] = []
    for clause in node.named_children:
        if clause.type != "import_clause":
            continue
        for c in clause.named_children:
            if c.type == "identifier":
                names.append("default")
            elif c.type == "namespace_import":
                names.append("<ns>")
            elif c.type == "named_imports":
                for spec in c.named_children:
                    if spec.type == "import_specifier":
                        n = spec.child_by_field_name("name")
                        names.append(_text(n, src))
    type_only = any(c.type == "type" for c in node.children)  # import type { X } from "./x"
    sf.imports.append(Import(spec=source, line=node.start_point[0] + 1, names=names or ["<side-effect>"],
                             kind="type" if type_only else "static"))


def _export(sf: SourceFile, node, src: bytes) -> None:
    line = node.start_point[0] + 1
    source = _string(node.child_by_field_name("source"), src)
    is_default = any(c.type == "default" for c in node.children)
    clause = next((c for c in node.named_children if c.type == "export_clause"), None)

    if source is not None:  # export ... from "./x"
        names = []
        if clause is not None:
            for spec in clause.named_children:
                if spec.type == "export_specifier":
                    name, alias = spec.child_by_field_name("name"), spec.child_by_field_name("alias")
                    names.append(_text(name, src))
                    sf.exports.append(Symbol(_text(alias or name, src), "reexport", line))
        sf.imports.append(Import(spec=source, line=line, names=names or ["*"], kind="reexport"))
        return

    if clause is not None:  # export { a, b as c }
        for spec in clause.named_children:
            if spec.type == "export_specifier":
                name, alias = spec.child_by_field_name("name"), spec.child_by_field_name("alias")
                sf.exports.append(Symbol(_text(alias or name, src), "variable", line))
        return

    decl = node.child_by_field_name("declaration")
    if is_default:
        sf.exports.append(Symbol("default", "default", line))
        return
    if decl is None:
        return
    if decl.type in DECLARATIONS:
        name = decl.child_by_field_name("name")
        if name is not None:
            sf.exports.append(Symbol(_text(name, src), DECLARATIONS[decl.type], line))
    elif decl.type in ("lexical_declaration", "variable_declaration"):
        for d in decl.named_children:
            if d.type == "variable_declarator":
                name = d.child_by_field_name("name")
                if name is not None and name.type == "identifier":
                    value = d.child_by_field_name("value")
                    kind = "function" if value is not None and value.type in ("arrow_function", "function_expression", "function") else "variable"
                    sf.exports.append(Symbol(_text(name, src), kind, line))


def _call(sf: SourceFile, node, src: bytes, out: dict) -> None:
    fn = node.child_by_field_name("function")
    if fn is None:
        return
    args = _args(node)
    line = node.start_point[0] + 1
    first = args[0] if args else None

    if fn.type == "import" or _text(fn, src) == "require":
        spec = _string(first, src) if first is not None and first.type == "string" else None
        if spec is None:
            sf.dynamic_imports = True
        else:
            sf.imports.append(Import(spec=spec, line=line, names=["<ns>"],
                                     kind="dynamic" if fn.type == "import" else "require"))
        return

    if fn.type == "identifier" and _text(fn, src) in FETCH_FUNCS and first is not None:
        t = _string(first, src)
        p = url_path(t) if t else None
        if p:
            method = _method_from_options(args[1] if len(args) > 1 else None, src)
            out["client_calls"].append(ClientCall(method, p, sf.path, line))
        return

    if fn.type != "member_expression":
        return
    if _text(fn, src) == "Deno.env.get" and first is not None:  # Supabase / Deno functions
        key = _string(first, src)
        if key:
            out["env_read"].append(EnvVar(key, sf.path, line))
        return
    prop = fn.child_by_field_name("property")
    verb = _text(prop, src) if prop is not None else ""
    obj = _object_name(fn, src)

    if verb == "listen" and first is not None and first.type == "number":
        _port(sf, out, _text(first, src), node, f"{obj}.listen({_text(first, src)})")
        return

    if verb.lower() not in ROUTE_VERBS | {"request"} or first is None:
        return
    path = _string(first, src)
    if path is None:
        return
    if _is_client(obj):
        p = url_path(path)
        if p:
            out["client_calls"].append(ClientCall(verb.upper() if verb != "request" else "ANY", p, sf.path, line))
    elif _is_router(obj) and len(args) >= 2 and path.startswith("/"):
        method = "ANY" if verb == "all" else verb.upper()
        out["routes"].append(Route(method, path, sf.path, line, "express"))


def _env_member(sf: SourceFile, node, src: bytes, out: dict) -> None:
    obj = node.child_by_field_name("object")
    if obj is None or obj.type != "member_expression":
        return
    if _text(obj, src) in ("process.env", "import.meta.env", "Bun.env"):
        prop = node.child_by_field_name("property")
        if prop is not None:
            out["env_read"].append(EnvVar(_text(prop, src), sf.path, node.start_point[0] + 1))


def _port(sf: SourceFile, out: dict, text: str, node, note: str) -> None:
    if re.fullmatch(r"\d{1,5}", text) and 0 < int(text) < 65536:
        out["ports"].append(Port(int(text), "code", sf.path, node.start_point[0] + 1, note=note))
