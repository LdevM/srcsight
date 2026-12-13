from conftest import DEMO

from srcsight.analysis import Ignore, Thresholds, _segments, analyze, impact, route_called
from srcsight.scan import scan


def rules(report):
    return sorted((f.rule, f.subject) for f in report.findings)


def test_demo_findings_are_exactly_the_planted_ones():
    from srcsight.config import load_config

    cfg = load_config(DEMO)
    report = analyze(scan(DEMO), thresholds=cfg.thresholds)
    assert rules(report) == sorted([
        ("broken-import", "backend/app/routes/orders.py:6"),
        ("port-conflict", "docker-compose.yml:3000"),
        ("circular-import", "backend/app/services/billing.py → backend/app/services/invoices.py → backend/app/services/billing.py"),
        ("exposed-data-port", "db:5432"),
        ("exposed-debug-port", "web:9229"),
        ("port-mismatch", "backend/Dockerfile"),
        ("high-blast-radius", "backend/app/config.py"),
        ("high-blast-radius", "backend/app/models.py"),
        ("orphan-file", "backend/app/legacy_reports.py"),
        ("orphan-file", "frontend/src/components/OldBanner.tsx"),
        ("uncalled-route", "GET /api/orders/export"),
        ("uncalled-route", "DELETE /api/users/{user_id}"),
        ("unused-dependency", "requests"),
        ("unused-dependency", "stripe"),
        ("unused-dependency", "lodash"),
        ("unused-dependency", "moment"),
        ("unused-env-var", "STRIPE_API_KEY"),
        ("unused-env-var", "LEGACY_MODE"),
        ("unused-export", "backend/app/models.py:Coupon"),
        ("unused-export", "backend/app/services/invoices.py:void_invoice"),
        ("unused-export", "backend/app/utils.py:format_money"),
        ("unused-export", "backend/app/utils.py:legacy_hash"),
        ("unused-export", "frontend/src/api/client.ts:getUser"),
        ("unused-export", "frontend/src/api/client.ts:listOrders"),
        ("unused-export", "frontend/src/components/UserCard.tsx:UserAvatar"),
        ("unused-export", "frontend/src/utils/format.ts:formatPercent"),
    ])
    assert report.counts() == {"high": 2, "medium": 4, "low": 18, "info": 2}
    assert len({f.id for f in report.findings}) == len(report.findings)


def test_impact_distances():
    report = analyze(scan(DEMO))
    dist = impact(report, "backend/app/config.py")
    assert dist["backend/app/db.py"] == 1 and dist["backend/app/main.py"] == 1
    assert dist["backend/app/routes/users.py"] == 2


def test_type_only_and_lazy_imports_dont_make_loops(make):
    root = make({
        "a.ts": "import type { B } from './b';\nexport const a = 1;",
        "b.ts": "import { a } from './a';\nexport type B = number; console.log(a);",
        "x.py": "def f():\n    from y import g\n    return g\n",
        "y.py": "from x import f\ndef g(): return f\n",
    })
    assert not [f for f in analyze(scan(root)).findings if f.rule == "circular-import"]


def test_python_cycle_found(make):
    root = make({"p/__init__.py": "", "p/a.py": "from .b import x\n", "p/b.py": "from .c import y\n",
                 "p/c.py": "from .a import z\n", "main.py": "from p import a\n"})
    cycles = [f for f in analyze(scan(root)).findings if f.rule == "circular-import"]
    assert len(cycles) == 1 and cycles[0].files == ["p/a.py", "p/b.py", "p/c.py"]


def test_unused_export_respects_namespace_star_and_strings(make):
    root = make({
        "main.py": "import lib\nfrom stars import *\nCONF = 'lib2.handler'\nlib.used()\n",
        "lib.py": "def used(): pass\ndef unused(): pass\n",
        "stars.py": "def anything(): pass\n",
        "lib2.py": "def handler(): pass\ndef dead(): pass\n",
        "other.py": "import lib2\n",
        "app.ts": "import * as u from './u';\nimport d from './d';\nu.one();\n",
        "u.ts": "export function one() {}\nexport function two() {}\n",
        "d.ts": "export default 1;\nexport const extra = 2;\n",
        "chart.tsx": "export type Row = {};\nexport default function Chart() {}\n",
        "tab.tsx": "import type { Row } from './chart';\nconst C = dynamic(() => import('./chart'));\n",
    })
    found = {f.subject for f in analyze(scan(root)).findings if f.rule == "unused-export"}
    # lib2 is named in a string ('lib2.handler'), so it's treated as loaded by a framework: its names are kept
    assert found == {"lib.py:unused", "u.ts:two", "d.ts:extra"}


def test_orphan_reachability(make):
    root = make({"main.py": "import used\n", "used.py": "", "old.py": "import older\n", "older.py": ""})
    orphans = {f.subject: f.title for f in analyze(scan(root)).findings if f.rule == "orphan-file"}
    assert set(orphans) == {"old.py", "older.py"}
    assert "only imported by unused files" in orphans["older.py"]


def test_dynamic_imports_lower_confidence(make):
    root = make({"main.py": "import importlib\nimportlib.import_module(name)\n", "old.py": ""})
    f = next(f for f in analyze(scan(root)).findings if f.rule == "orphan-file")
    assert f.confidence == "low"


def test_optional_import_is_not_broken(make):
    root = make({"p/__init__.py": "try:\n    from ._speedups import x\nexcept ImportError:\n    x = None\n"
                                  "from .gone import y\n"})
    broken = [f for f in analyze(scan(root)).findings if f.rule == "broken-import"]
    assert [f.facts for f in broken] == ["`.gone`"]


def test_route_matching():
    calls = [("GET", _segments("/api/v1/users/*")), ("POST", _segments("/orders"))]
    assert route_called(_segments("/users/{id}"), "GET", calls)  # unknown mount prefix
    assert route_called(_segments("/api/v1/users/:id"), "ANY", calls)
    assert not route_called(_segments("/users/{id}"), "DELETE", calls)
    assert route_called(_segments("/api/orders"), "POST", calls)  # base URL in a variable
    assert not route_called(_segments("/users"), "GET", calls)


def test_no_clients_means_routes_not_checked(make):
    root = make({"app.py": "@app.get('/secret')\ndef s(): pass\n"})
    report = analyze(scan(root))
    assert not [f for f in report.findings if f.rule == "uncalled-route"]
    assert "uncalled-route" in report.not_checked


def test_dependencies(make):
    root = make({
        "requirements.txt": "PyYAML\nbeautifulsoup4\nuvicorn\nflask\nunusedlib\n",
        "app.py": "import yaml\nfrom bs4 import BeautifulSoup\n",
        "package.json": '{"dependencies": {"react": "1", "left-pad": "1", "concurrently": "1", "serve": "1"},'
                        '"scripts": {"start": "serve dist"}}',
        "ui.tsx": "export const x = <div/>;",
    })
    found = {f.subject for f in analyze(scan(root)).findings if f.rule == "unused-dependency"}
    assert found == {"flask", "unusedlib", "left-pad"}


def test_env_vars(make):
    root = make({
        ".env.example": "DATABASE_URL=\nOLD_TOKEN=\nNODE_ENV=\nAWS_REGION=\nSETTING_FROM_ATTR=\n",
        "app.py": "import os\nos.getenv('DATABASE_URL')\nsettings.SETTING_FROM_ATTR\n",
    })
    found = {f.subject for f in analyze(scan(root)).findings if f.rule == "unused-env-var"}
    assert found == {"OLD_TOKEN"}


def test_port_rules(make):
    root = make({
        "compose.yaml": """
services:
  a: {image: nginx, ports: ["80:80"]}
  b: {image: caddy, ports: ["80:8080"]}
  c: {image: "nginx", ports: ["127.0.0.1:81:80"]}
  d: {image: nginx, ports: ["127.0.0.2:81:80"]}
  cache: {image: "redis:7", ports: ["127.0.0.1:6379:6379"]}
  mongo: {image: "mongo:8", ports: ["27017:27017"]}
  api: {build: ./api, ports: ["5000:5000"]}
""",
        "api/server.js": "app.listen(3000);\n",
        "api/Dockerfile": "EXPOSE 3000\n",
    })
    found = sorted((f.rule, f.subject) for f in analyze(scan(root)).findings if f.rule.startswith(("port", "exposed")))
    assert found == [("exposed-data-port", "mongo:27017"), ("port-conflict", "compose.yaml:80"),
                     ("port-mismatch", "api:5000")]


def test_blast_radius_threshold(make):
    files = {"core.py": "", **{f"m{i}.py": "import core\n" for i in range(12)}}
    report = analyze(scan(make(files)), thresholds=Thresholds(blast_radius_min_files=10))
    assert [f.subject for f in report.findings if f.rule == "high-blast-radius"] == ["core.py"]


def test_ignores(make):
    root = make({"main.py": "", "old.py": "", "legacy/x.py": ""})
    report = analyze(scan(root), ignore=[Ignore(rule="orphan-file", files=["legacy/*"], reason="kept")])
    assert {f.subject for f in report.findings} == {"old.py"}
    assert report.ignored[0].reason == "kept"
    fid = report.findings[0].id
    report = analyze(scan(root), ignore=[Ignore(ids=[fid])])
    assert {f.subject for f in report.findings} == {"legacy/x.py"}


def test_cron_webhook_and_config_paths(make):
    root = make({
        "vercel.json": '{"crons": [{"path": "/api/report", "schedule": "0 5 * * *"}]}',
        "api.py": "@app.get('/api/cron/cleanup')\ndef a(): pass\n@app.post('/api/webhooks/stripe')\ndef b(): pass\n"
                  "@app.get('/api/report')\ndef c(): pass\n@app.get('/api/dead')\ndef d(): pass\n",
        "web.ts": "fetch('/api/other');",
    })
    found = {f.subject for f in analyze(scan(root)).findings if f.rule == "uncalled-route"}
    assert found == {"GET /api/dead"}
