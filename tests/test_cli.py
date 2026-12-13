import json

import pytest
from conftest import DEMO

from srcsight.cli import main
from srcsight.config import ConfigError, parse_config


def test_report_text_and_fail_on(capsys):
    assert main(["report", str(DEMO)]) == 0
    out = capsys.readouterr().out
    assert "srcsight · demo_project" in out and "Import loops" in out
    assert main(["report", str(DEMO), "--fail-on", "high"]) == 1
    capsys.readouterr()


def test_report_json_and_markdown(capsys, tmp_path):
    assert main(["report", str(DEMO), "-f", "json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["summary"]["findings"]["high"] == 2
    assert {"findings", "edges", "metrics", "scan"} <= set(data)
    md = tmp_path / "r.md"
    assert main(["report", str(DEMO), "-f", "markdown", "-o", str(md)]) == 0
    assert "### Ports" in md.read_text(encoding="utf-8")


def test_html(tmp_path, capsys):
    out = tmp_path / "page.html"
    assert main(["html", str(DEMO), "-o", str(out)]) == 0
    html = out.read_text(encoding="utf-8")
    assert "cytoscape" in html and "const DATA = {" in html and "__DATA__" not in html
    assert "</script" not in html.split("const DATA = ", 1)[1].split("\n", 1)[0]


def test_demo(tmp_path, capsys):
    assert main(["demo", "--no-open", "-o", str(tmp_path / "d.html")]) == 0
    assert (tmp_path / "d.html").stat().st_size > 100_000


def test_impact(capsys):
    assert main(["impact", "backend/app/config.py", "-C", str(DEMO)]) == 0
    out = capsys.readouterr().out
    assert "can affect 5 of 20 other files" in out
    assert "Import it directly (2):" in out
    with pytest.raises(SystemExit):
        main(["impact", "nope.py", "-C", str(DEMO)])


def test_ignore_flag_and_unknown_rule(capsys):
    assert main(["report", str(DEMO), "--ignore", "broken-import", "--ignore", "port-conflict", "--fail-on", "high"]) == 0
    capsys.readouterr()
    with pytest.raises(SystemExit):
        main(["report", str(DEMO), "--ignore", "nope"])


def test_init_and_config_file(make, capsys):
    root = make({"main.py": "", "old.py": "", "legacy/x.py": ""})
    assert main(["init", str(root)]) == 0
    with pytest.raises(SystemExit):
        main(["init", str(root)])
    (root / "srcsight.toml").write_text(
        'exclude = ["legacy"]\nfail_on = "low"\n[[ignore]]\nrule = "orphan-file"\nfiles = ["nothing/*"]\n',
        encoding="utf-8")
    assert main(["report", str(root)]) == 1  # old.py is an orphan (low) and fail_on = "low"
    out = capsys.readouterr().out
    assert "old.py" in out and "legacy" not in out


def test_template_parses():
    from srcsight.config import TEMPLATE, tomllib

    cfg = parse_config(tomllib.loads(TEMPLATE))
    assert cfg.exclude == [] and cfg.ignore == []


@pytest.mark.parametrize("data, msg", [
    ({"nope": 1}, "unknown key"),
    ({"fail_on": "huge"}, "fail_on"),
    ({"thresholds": {"x": 1}}, "unknown threshold"),
    ({"ignore": [{"rule": "nope"}]}, "unknown rule"),
    ({"ignore": [{"reason": "x"}]}, "give `rule`"),
    ({"exclude": "x"}, "list of strings"),
])
def test_config_errors(data, msg):
    with pytest.raises(ConfigError, match=msg):
        parse_config(data)


def test_pyproject_section(make, capsys):
    root = make({"pyproject.toml": '[tool.srcsight]\nexclude = ["old.py"]\n', "main.py": "", "old.py": ""})
    main(["report", str(root)])
    assert "old.py" not in capsys.readouterr().out


def test_rules(capsys):
    assert main(["rules"]) == 0
    assert "uncalled-route" in capsys.readouterr().out
