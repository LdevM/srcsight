from pathlib import Path

import pytest

DEMO = Path(__file__).resolve().parents[1] / "src" / "srcsight" / "demo_project"


@pytest.fixture
def make(tmp_path):
    """make({"pkg/a.py": "import x"}) -> folder with those files."""

    def _make(files: dict[str, str]) -> Path:
        for rel, text in files.items():
            p = tmp_path / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return tmp_path

    return _make
