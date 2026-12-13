from srcsight.scan import ScanOptions, scan


def targets(project, path):
    return sorted(i.target for i in project.file(path).imports if i.target)


def test_python_resolution_src_layout(make):
    root = make({
        "pyproject.toml": '[project]\nname = "pkg"\n[project.scripts]\npkg = "pkg.cli:main"\n',
        "src/pkg/__init__.py": "",
        "src/pkg/cli.py": "from pkg import core\nfrom .util import helper\nimport pkg.models\n",
        "src/pkg/core.py": "from . import util\n",
        "src/pkg/util.py": "def helper(): pass\n",
        "src/pkg/models.py": "",
        "tests/test_core.py": "from pkg.core import x\n",
    })
    p = scan(root)
    assert targets(p, "src/pkg/cli.py") == ["src/pkg/core.py", "src/pkg/models.py", "src/pkg/util.py"]
    assert targets(p, "src/pkg/core.py") == ["src/pkg/util.py"]
    assert targets(p, "tests/test_core.py") == ["src/pkg/core.py"]
    assert p.file("src/pkg/cli.py").entry_reason == "a [project.scripts] entry point"
    assert p.file("tests/test_core.py").entry
    assert p.library


def test_python_sibling_script_import(make):
    root = make({"tools/run.py": "import helpers\n", "tools/helpers.py": ""})
    p = scan(root)
    assert targets(p, "tools/run.py") == ["tools/helpers.py"]


def test_ts_paths_index_and_js_extension(make):
    root = make({
        "web/tsconfig.json": '{ // comment\n "compilerOptions": { "baseUrl": ".", "paths": {"@/*": ["src/*"]}, }, }',
        "web/src/main.tsx": "import { a } from '@/lib';\nimport b from './b.js';\nimport c from 'components/c';\n",
        "web/src/lib/index.ts": "export const a = 1;",
        "web/src/b.ts": "export default 1;",
        "web/components/c.tsx": "export default 1;",
    })
    p = scan(root)
    assert targets(p, "web/src/main.tsx") == ["web/components/c.tsx", "web/src/b.ts", "web/src/lib/index.ts"]


def test_unresolved_alias_is_local_not_a_package(make):
    root = make({
        "tsconfig.json": '{"compilerOptions": {"paths": {"@/*": ["src/*"]}}}',
        "src/a.ts": "import x from '@/missing';\nimport y from 'react';\n",
    })
    imps = {i.spec: i for i in scan(root).file("src/a.ts").imports}
    assert imps["@/missing"].local and imps["@/missing"].package is None
    assert imps["react"].package == "react" and not imps["react"].local


def test_entry_points(make):
    root = make({
        "package.json": '{"main": "lib/index.js", "scripts": {"seed": "node scripts/seed.js", "x": "tsx tools/gen.ts"}}',
        "lib/index.js": "", "tools/gen.ts": "", "src/app/dashboard/page.tsx": "", "src/pages/about.tsx": "",
        "src/thing.test.ts": "", "vite.config.ts": "", "index.html": '<script type="module" src="/src/boot.ts"></script>',
        "src/boot.ts": "", "src/lonely.ts": "", "manage.py": "", "plugins/x.py": "",
        "ext/manifest.json": '{"background": {"service_worker": "src/bg.js"}}', "ext/src/bg.js": "",
        "desktop/main.js": "win.loadPreload(path.join(__dirname, 'win', 'preload.js'))", "desktop/win/preload.js": "",
    })
    p = scan(root, ScanOptions(entry=["plugins/*.py"]))
    entries = {f.path for f in p.files if f.entry}
    assert entries == {"lib/index.js", "tools/gen.ts", "src/app/dashboard/page.tsx", "src/pages/about.tsx",
                       "src/thing.test.ts", "vite.config.ts", "src/boot.ts", "manage.py", "plugins/x.py",
                       "ext/src/bg.js", "desktop/main.js", "desktop/win/preload.js"}


def test_exclude_and_skip_dirs(make):
    root = make({"node_modules/x/index.js": "", "a.py": "", "legacy/b.py": "", "dist/c.js": ""})
    p = scan(root, ScanOptions(exclude=["legacy"]))
    assert [f.path for f in p.files] == ["a.py"]


def test_next_api_routes(make):
    root = make({
        "pages/api/users/[id].ts": "export default function h() {}",
        "app/api/orders/route.ts": "export async function GET() {}\nexport async function POST() {}",
    })
    p = scan(root)
    assert sorted((r.method, r.path) for r in p.routes) == [
        ("ANY", "/api/users/*"), ("GET", "/api/orders"), ("POST", "/api/orders")]
