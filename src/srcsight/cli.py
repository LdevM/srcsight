"""The ``srcsight`` command."""

from __future__ import annotations

import argparse
import os
import sys
import webbrowser
from importlib.resources import as_file
from importlib.resources import files as resource_files
from pathlib import Path

from . import __version__
from .analysis import RULE_DOCS, RULES, SEVERITIES, Ignore, Report, analyze, impact, rule_name
from .config import TEMPLATE, ConfigError, load_config
from .render import to_html, to_json, to_markdown, to_text
from .scan import ScanOptions, scan


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("path", nargs="?", default=".", help="project folder (default: current folder)")
    p.add_argument("--config", type=Path, help="config file (default: srcsight.toml or [tool.srcsight] in pyproject.toml)")
    p.add_argument("--exclude", action="append", default=[], metavar="GLOB", help="skip files matching GLOB (repeatable)")
    p.add_argument("--ignore", action="append", default=[], metavar="RULE", help="hide findings of RULE (repeatable)")


def build(args) -> tuple[Report, str | None]:
    """The report, and the config's `fail_on`."""
    root = Path(args.path)
    if not root.is_dir():
        raise SystemExit(f"srcsight: {root} is not a folder")
    try:
        cfg = load_config(root, args.config)
    except ConfigError as e:
        raise SystemExit(f"srcsight: {e}") from e
    for rule in args.ignore:
        if rule not in RULE_DOCS:
            raise SystemExit(f"srcsight: unknown rule `{rule}` (see `srcsight rules`)")
    project = scan(root, ScanOptions(exclude=cfg.exclude + args.exclude, entry=cfg.entry))
    ignores = cfg.ignore + [Ignore(rule=r, source="--ignore") for r in args.ignore]
    return analyze(project, ignore=ignores, thresholds=cfg.thresholds), cfg.fail_on


def _write(text: str, output: str | None) -> None:
    if output and output != "-":
        Path(output).write_text(text, encoding="utf-8")
        print(f"Wrote {output}", file=sys.stderr)
    else:
        sys.stdout.write(text)


def cmd_html(args) -> int:
    report, _ = build(args)
    out = Path(args.output or "srcsight.html")
    out.write_text(to_html(report), encoding="utf-8")
    c = report.counts()
    print(f"Wrote {out}  ({len(report.project.files)} files, {len(report.findings)} findings: "
          f"{c['high']} high, {c['medium']} medium)", file=sys.stderr)
    if args.open:
        webbrowser.open(out.resolve().as_uri())
    return 0


def cmd_report(args) -> int:
    report, config_fail_on = build(args)
    if args.format == "json":
        text = to_json(report) + "\n"
    elif args.format == "markdown":
        text = to_markdown(report)
    else:
        color = args.output in (None, "-") and sys.stdout.isatty() and not os.environ.get("NO_COLOR")
        text = to_text(report, verbose=args.verbose, color=color)
    _write(text, args.output)
    fail_on = args.fail_on or config_fail_on
    return 1 if fail_on and report.fails(fail_on) else 0


def cmd_impact(args) -> int:
    report, _ = build(args)
    target = Path(args.file)
    root = Path(args.path).resolve()
    rel = target.resolve().relative_to(root).as_posix() if target.is_absolute() or target.exists() else args.file
    if not report.project.file(rel):
        raise SystemExit(f"srcsight: {rel} is not a source file of {root.name} (paths are relative to the project)")
    dist = impact(report, rel)
    total = len(report.project.files) - 1
    print(f"Changing {rel} can affect {len(dist)} of {total} other files ({round(len(dist) * 100 / max(total, 1))}%).")
    by_level: dict[int, list[str]] = {}
    for path, d in dist.items():
        by_level.setdefault(d, []).append(path)
    for d in sorted(by_level):
        label = "Import it directly" if d == 1 else f"{d} steps away"
        print(f"\n{label} ({len(by_level[d])}):")
        for p in sorted(by_level[d]):
            print(f"  {p}")
    return 0


def cmd_demo(args) -> int:
    ref = resource_files("srcsight") / "demo_project"
    with as_file(ref) as path:
        args.path = str(path)
        report, _ = build(args)
    out = Path(args.output or "srcsight-demo.html")
    out.write_text(to_html(report), encoding="utf-8")
    print(f"Wrote {out}: a small shop (FastAPI + React + Docker Compose) with {len(report.findings)} planted "
          "problems. Run `srcsight report` on your own project next.", file=sys.stderr)
    if not args.no_open:
        webbrowser.open(out.resolve().as_uri())
    return 0


def cmd_init(args) -> int:
    path = Path(args.path) / "srcsight.toml"
    if path.exists() and not args.force:
        raise SystemExit(f"srcsight: {path} already exists (use --force to overwrite)")
    path.write_text(TEMPLATE, encoding="utf-8")
    print(f"Wrote {path}", file=sys.stderr)
    return 0


def cmd_rules(args) -> int:
    for rule in RULES:
        name = rule_name(rule)
        doc = RULE_DOCS[name]
        print(f"{name:20} {doc.category:11} {doc.heading}")
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="srcsight",
        description="See your codebase as a graph: what depends on what, what can break, dead code, "
                    "unused APIs and exposed ports.",
    )
    p.add_argument("--version", action="version", version=f"srcsight {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    h = sub.add_parser("html", help="write the interactive page")
    _add_common(h)
    h.add_argument("-o", "--output", help="output file (default: srcsight.html)")
    h.add_argument("--open", action="store_true", help="open it in the browser")
    h.set_defaults(func=cmd_html)

    r = sub.add_parser("report", help="print the findings (text, Markdown or JSON); good for CI")
    _add_common(r)
    r.add_argument("-f", "--format", choices=("text", "markdown", "json"), default="text")
    r.add_argument("-o", "--output", help="write to a file instead of stdout")
    r.add_argument("-v", "--verbose", action="store_true", help="explain each finding and show ids")
    r.add_argument("--fail-on", choices=SEVERITIES, help="exit with code 1 if a finding is this severe or worse")
    r.set_defaults(func=cmd_report)

    i = sub.add_parser("impact", help="list the files a change to FILE can affect")
    i.add_argument("file", help="a source file, relative to the project folder")
    i.add_argument("-C", "--project", dest="path", default=".", help="project folder (default: current folder)")
    i.add_argument("--config", type=Path)
    i.add_argument("--exclude", action="append", default=[], metavar="GLOB")
    i.set_defaults(func=cmd_impact, ignore=[])

    d = sub.add_parser("demo", help="open the page for a sample project with planted problems")
    d.add_argument("-o", "--output", help="output file (default: srcsight-demo.html)")
    d.add_argument("--no-open", action="store_true", help="don't open the browser")
    d.set_defaults(func=cmd_demo, config=None, exclude=[], ignore=[])

    n = sub.add_parser("init", help="write a commented srcsight.toml")
    n.add_argument("path", nargs="?", default=".")
    n.add_argument("--force", action="store_true")
    n.set_defaults(func=cmd_init)

    ru = sub.add_parser("rules", help="list the rules")
    ru.set_defaults(func=cmd_rules)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles aren't UTF-8: never crash on "·" or "→"
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    args = parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
