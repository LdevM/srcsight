from srcsight.model import SourceFile
from srcsight.parsers import infra
from srcsight.parsers import javascript as js
from srcsight.parsers import python as py


def out():
    return {k: [] for k in ("routes", "client_calls", "ports", "env_read", "env_defined", "dependencies")}


def parse_py(src):
    sf, o = SourceFile("app/x.py", "python"), out()
    py.parse(sf, src, o)
    return sf, o


def parse_js(src, dialect="typescript", path="src/x.ts"):
    sf, o = SourceFile(path, "typescript"), out()
    js.parse(sf, src, o, dialect)
    return sf, o


# ---------------------------------------------------------------- Python

def test_python_import_kinds():
    sf, _ = parse_py(
        "import os\nfrom .a import b\nfrom typing import TYPE_CHECKING\n"
        "if TYPE_CHECKING:\n    from .types import T\n"
        "try:\n    import ujson\nexcept ImportError:\n    ujson = None\n"
        "def f():\n    from .heavy import thing\n    return thing\n"
    )
    kinds = {i.spec: (i.kind, i.names) for i in sf.imports}
    assert kinds["os"] == ("static", ["<ns>"])
    assert kinds[".a"] == ("static", ["b"])
    assert kinds[".types"][0] == "type"
    assert kinds["ujson"][0] == "optional"
    assert kinds[".heavy"][0] == "lazy"


def test_python_exports_and_usage():
    sf, _ = parse_py(
        "__all__ = ['api']\nX = 1\n_private = 2\n\ndef api(): return helper()\n"
        "def helper(): pass\n\n@app.get('/x')\ndef view(): pass\n\nclass K: pass\n"
    )
    names = {s.name: s for s in sf.exports}
    assert set(names) == {"X", "_private", "api", "helper", "view", "K"}
    assert names["view"].decorated
    assert sf.all_names == ["api"]
    assert "helper" in sf.used_names  # called by api()
    assert "X" not in sf.used_names  # only assigned


def test_python_routes():
    _, o = parse_py(
        "router = APIRouter(prefix='/api/users')\n"
        "@router.get('/{id}')\ndef a(): pass\n"
        "@app.route('/login', methods=['GET', 'POST'])\ndef b(): pass\n"
        "@app.post('')\ndef c(): pass\n"
    )
    assert [(r.method, r.path, r.framework) for r in o["routes"]] == [
        ("GET", "/api/users/{id}", "fastapi"), ("GET", "/login", "flask"), ("POST", "/login", "flask"),
        ("POST", "/", "fastapi"),
    ]


def test_django_urls():
    sf, o = SourceFile("shop/urls.py", "python"), out()
    py.parse(sf, "urlpatterns = [path('orders/<int:pk>/', views.detail), path('api/', include('api.urls'))]", o)
    assert [(r.method, r.path) for r in o["routes"]] == [("ANY", "orders/<int:pk>/")]
    assert "api.urls" in sf.string_refs


def test_python_env_ports_and_clients():
    _, o = parse_py(
        "import os\nA = os.getenv('A')\nB = os.environ['B']\nC = os.environ.get('C')\n"
        "port = int(os.getenv('PORT', '5000'))\n"
        "class S(BaseSettings):\n    redis_url: str\n"
        "uvicorn.run(app, port=8000)\n"
        "requests.get(f'{BASE}/api/items/{id}')\nhttpx.post('https://x.io/v1/pay')\n"
    )
    assert {e.name for e in o["env_read"]} == {"A", "B", "C", "PORT", "REDIS_URL"}
    assert sorted(p.number for p in o["ports"]) == [5000, 8000]
    assert [(c.method, c.path) for c in o["client_calls"]] == [("GET", "/api/items/*"), ("POST", "/v1/pay")]


def test_python_syntax_error_is_recorded():
    sf, _ = parse_py("def broken(:\n")
    assert sf.parse_error and not sf.imports


# ---------------------------------------------------------------- JavaScript / TypeScript

def test_js_imports_and_exports():
    sf, _ = parse_js(
        "import a, { b as c } from './x';\nimport * as ns from 'lib';\nimport type { T } from './types';\n"
        "import './polyfill';\nconst r = require('./cjs');\nconst lazy = () => import('./lazy');\n"
        "export { d } from './d';\nexport * from './all';\n"
        "export const f = () => 1;\nexport function g() {}\nexport default class K {}\nexport interface I {}\n"
        "const h = 1;\nexport { h as hh };\n"
    )
    imps = {i.spec: (i.kind, i.names) for i in sf.imports}
    assert imps["./x"] == ("static", ["default", "b"])
    assert imps["lib"] == ("static", ["<ns>"])
    assert imps["./types"][0] == "type"
    assert imps["./polyfill"] == ("static", ["<side-effect>"])
    assert imps["./cjs"][0] == "require"
    assert imps["./lazy"][0] == "dynamic"
    assert imps["./d"] == ("reexport", ["d"])
    assert imps["./all"] == ("reexport", ["*"])
    assert {s.name for s in sf.exports} == {"d", "f", "g", "default", "I", "hh"}


def test_js_dynamic_import_with_variable():
    sf, _ = parse_js("const m = await import(`./locales/${lang}`);")
    assert sf.dynamic_imports


def test_js_routes_clients_env_ports():
    _, o = parse_js(
        "router.get('/users/:id', handler);\napp.post('/orders', auth, create);\n"
        "map.get('/not-a-route');\n"
        "fetch(`${API}/api/users/${id}`);\nfetch('/api/orders', { method: 'POST' });\n"
        "axios.delete('/api/users/' + id);\nthis.http.get('/api/me');\n"
        "const key = process.env.STRIPE_KEY; const u = import.meta.env.VITE_URL; process.env['X'];\n"
        "app.listen(process.env.PORT || 4000);\nserver.listen(3000);\n",
        dialect="tsx", path="src/x.tsx",
    )
    assert [(r.method, r.path) for r in o["routes"]] == [("GET", "/users/:id"), ("POST", "/orders")]
    assert [(c.method, c.path) for c in o["client_calls"]] == [
        ("GET", "/api/users/*"), ("POST", "/api/orders"), ("DELETE", "/api/users/*"), ("GET", "/api/me")]
    assert {e.name for e in o["env_read"]} == {"STRIPE_KEY", "VITE_URL", "X", "PORT"}
    assert sorted(p.number for p in o["ports"]) == [3000, 4000]


def test_js_own_file_usage():
    sf, _ = parse_js("export function used() {}\nexport function unused() {}\nused();\n")
    assert "used" in sf.used_names and "unused" not in sf.used_names


# ---------------------------------------------------------------- infrastructure

def test_compose_ports():
    o = out()
    infra.parse_compose("docker-compose.yml", """
services:
  api:
    build: ./api
    ports: ["8080:80", "127.0.0.1:9229:9229/tcp", "5000"]
    environment: [API_KEY=x, "MODE"]
  db:
    image: postgres:17
    ports:
      - target: 5432
        published: 5433
        host_ip: 0.0.0.0
    environment:
      POSTGRES_PASSWORD: ${DB_PASSWORD}
""", o)
    got = [(p.service, p.host, p.number, p.bind, p.context) for p in o["ports"]]
    assert got == [("api", 8080, 80, None, "api"), ("api", 9229, 9229, "127.0.0.1", "api"),
                   ("api", None, 5000, None, "api"), ("db", 5433, 5432, "0.0.0.0", None)]
    assert {e.name for e in o["env_defined"]} == {"API_KEY", "MODE"}  # image-only services don't count
    assert {e.name for e in o["env_read"]} == {"DB_PASSWORD"}


def test_dockerfile_kubernetes_env():
    o = out()
    infra.parse_dockerfile("svc/Dockerfile", "FROM x\nENV PORT=8080 MODE=prod\nEXPOSE 8080/tcp 9000\n", o)
    infra.parse_kubernetes("k8s/svc.yaml", "apiVersion: v1\nkind: Service\nmetadata: {name: web}\n"
                           "spec:\n  ports:\n  - port: 80\n    targetPort: 8080\n", o)
    infra.parse_env(".env.example", "# comment\nexport A=1\nB=\n", o)
    assert [(p.source, p.number) for p in o["ports"]] == [
        ("dockerfile", 8080), ("dockerfile", 8080), ("dockerfile", 9000), ("k8s", 80), ("k8s", 8080)]
    assert [e.name for e in o["env_defined"]] == ["PORT", "MODE", "A", "B"]


def test_manifests():
    o = out()
    infra.parse_requirements("requirements-dev.txt", "pytest>=8  # tests\n-r base.txt\n", o)
    info = infra.parse_pyproject("pyproject.toml", '[project]\nname = "x"\ndependencies = ["PyYAML>=6", "rich[jupyter]"]\n'
                                 '[project.optional-dependencies]\ndev = ["ruff"]\n[project.scripts]\nx = "x.cli:main"\n', o)
    pkg = infra.parse_package_json("web/package.json", '{"private": true, "main": "index.js", "bin": {"x": "bin/x.js"},'
                                   '"scripts": {"dev": "vite"}, "dependencies": {"react": "19"}, "devDependencies": {"vite": "6"}}', o)
    assert [(d.name, d.dev) for d in o["dependencies"]] == [
        ("pytest", True), ("PyYAML", False), ("rich", False), ("ruff", True), ("react", False), ("vite", True)]
    assert info == {"scripts": ["x.cli:main"], "library": True}
    assert pkg["targets"] == ["index.js", "bin/x.js"] and pkg["library"] is False
