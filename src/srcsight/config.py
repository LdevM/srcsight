"""Project configuration: ``srcsight.toml`` or ``[tool.srcsight]`` in ``pyproject.toml``.

Looked up in the scanned folder. Everything is optional; see ``TEMPLATE`` (written
by ``srcsight init``) for every key.
"""

from __future__ import annotations

from dataclasses import dataclass, field, fields
from pathlib import Path

from .analysis import RULE_DOCS, SEVERITIES, Ignore, Thresholds

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    import tomli as tomllib


class ConfigError(ValueError):
    pass


@dataclass
class Config:
    exclude: list[str] = field(default_factory=list)
    entry: list[str] = field(default_factory=list)
    ignore: list[Ignore] = field(default_factory=list)
    thresholds: Thresholds = field(default_factory=Thresholds)
    fail_on: str | None = None
    source: str | None = None  # the file it came from


TEMPLATE = """\
# srcsight configuration. Every key is optional.
# Docs: https://github.com/LdevM/srcsight#configuration-srcsighttoml

# Folders or files to skip (globs relative to this file). .gitignore is already respected.
exclude = [
  # "legacy/**",
]

# Files that run without being imported (plugins, scripts loaded by name...).
# Tests, CLIs, framework pages and config files are detected automatically.
entry = [
  # "scripts/*.py",
]

# `srcsight report` exits with code 1 when a finding has this severity or worse.
# fail_on = "high"

[thresholds]
# blast_radius_min_files = 10    # high-blast-radius: at least this many dependent files...
# blast_radius_min_share = 0.2   # ...and at least this share of the project
# blast_radius_max_findings = 5  # report only the top N

# Hide findings you've checked. Reports still list what was ignored, and why.
# [[ignore]]
# rule = "uncalled-route"                      # or "*" for every rule
# files = ["backend/app/routes/webhooks.py"]   # globs; leave out for everywhere
# reason = "Called by Stripe, not by our frontend"
#
# [[ignore]]
# ids = ["3f2a9c1b"]                           # exact findings, ids shown by `srcsight report -v`
# reason = "Kept on purpose"
"""


def find_config(root: Path) -> Path | None:
    for name in ("srcsight.toml", ".srcsight.toml"):
        if (root / name).is_file():
            return root / name
    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            return None
        if "srcsight" in (data.get("tool") or {}):
            return pyproject
    return None


def load_config(root: Path, explicit: Path | None = None) -> Config:
    path = explicit or find_config(root)
    if path is None:
        return Config()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise ConfigError(f"can't read {path}: {e}") from e
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{path} is not valid TOML: {e}") from e
    if path.name == "pyproject.toml":
        data = (data.get("tool") or {}).get("srcsight") or {}
    return parse_config(data, str(path.name))


def _strings(value, key: str, where: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{where}: `{key}` must be a list of strings")
    return value


def parse_config(data: dict, source: str = "srcsight.toml") -> Config:
    known = {"exclude", "entry", "ignore", "thresholds", "fail_on"}
    unknown = set(data) - known
    if unknown:
        raise ConfigError(f"{source}: unknown key(s) {', '.join(sorted(unknown))}; expected {', '.join(sorted(known))}")
    cfg = Config(source=source)
    cfg.exclude = _strings(data.get("exclude", []), "exclude", source)
    cfg.entry = _strings(data.get("entry", []), "entry", source)

    fail_on = data.get("fail_on")
    if fail_on is not None and fail_on not in SEVERITIES:
        raise ConfigError(f"{source}: `fail_on` must be one of {', '.join(SEVERITIES)}")
    cfg.fail_on = fail_on

    th = data.get("thresholds", {})
    if not isinstance(th, dict):
        raise ConfigError(f"{source}: [thresholds] must be a table")
    allowed = {f.name: f.type for f in fields(Thresholds)}
    for k, v in th.items():
        if k not in allowed:
            raise ConfigError(f"{source}: unknown threshold `{k}`; expected one of {', '.join(sorted(allowed))}")
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise ConfigError(f"{source}: threshold `{k}` must be a number")
        setattr(cfg.thresholds, k, v)

    for i, item in enumerate(data.get("ignore", []), 1):
        where = f"{source}: [[ignore]] #{i}"
        if not isinstance(item, dict):
            raise ConfigError(f"{where} must be a table")
        extra = set(item) - {"rule", "files", "reason", "ids"}
        if extra:
            raise ConfigError(f"{where}: unknown key(s) {', '.join(sorted(extra))}")
        rule = item.get("rule", "*")
        if rule != "*" and rule not in RULE_DOCS:
            raise ConfigError(f"{where}: unknown rule `{rule}`; see `srcsight rules`")
        ids = _strings(item["ids"], "ids", where) if "ids" in item else None
        files = _strings(item["files"], "files", where) if "files" in item else None
        if ids is None and "rule" not in item:
            raise ConfigError(f"{where}: give `rule` (and optionally `files`) or `ids`")
        cfg.ignore.append(Ignore(rule=rule, files=files, reason=item.get("reason"), source=source, ids=ids))
    return cfg
