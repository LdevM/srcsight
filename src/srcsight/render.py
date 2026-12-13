"""Report -> terminal text, Markdown, JSON and the interactive HTML page."""

from __future__ import annotations

import html
import json
from collections import defaultdict
from importlib.resources import files as resource_files

from . import __version__
from .analysis import RULE_DOCS, SEVERITIES, Finding, Report

CATEGORIES = ("references", "dead code", "APIs", "ports")
COLORS = {"high": "\033[31m", "medium": "\033[33m", "low": "\033[36m", "info": "\033[90m"}
BOLD, DIM, RESET = "\033[1m", "\033[2m", "\033[0m"


def summary_line(report: Report) -> str:
    p = report.project
    return (f"{len(p.files)} files · {len(report.edges)} imports between them · "
            f"{len(p.routes)} API routes · {len(p.ports)} ports")


def counts_line(report: Report) -> str:
    c = report.counts()
    return " · ".join(f"{c[s]} {s}" for s in SEVERITIES)


def _by_rule(findings: list[Finding]) -> dict[str, list[Finding]]:
    groups: dict[str, list[Finding]] = defaultdict(list)
    for f in findings:
        groups[f.rule].append(f)
    return groups


def _loc(f: Finding) -> str:
    if f.file and f.line:
        return f"{f.file}:{f.line}"
    return f.file or ""


def to_text(report: Report, verbose: bool = False, color: bool = False) -> str:
    def c(code: str, s: str) -> str:
        return f"{code}{s}{RESET}" if color else s

    out = [c(BOLD, f"srcsight · {report.project.root}"), summary_line(report), counts_line(report), ""]
    if not report.findings:
        out.append("No findings. 🎉")
    for sev in SEVERITIES:
        items = [f for f in report.findings if f.severity == sev]
        if not items:
            continue
        out.append(c(COLORS[sev] + BOLD, sev.upper()))
        for rule, group in _by_rule(items).items():
            out.append(f"  {c(BOLD, RULE_DOCS[rule].heading)} ({len(group)})  {c(DIM, rule)}")
            last_detail = None
            for f in group:
                conf = "" if f.confidence == "high" else c(DIM, f"  [{f.confidence} confidence]")
                out.append(f"    • {f.title}{conf}")
                if verbose:
                    if f.detail != last_detail:  # rules with a generic explanation print it once
                        out.append(c(DIM, f"      {f.detail}"))
                    last_detail = f.detail
                    if f.suggestion:
                        out.append(f"      → {f.suggestion}")
                    out.append(c(DIM, f"      {_loc(f)}  id: {f.id}"))
        out.append("")
    if report.ignored:
        out.append(c(DIM, f"{len(report.ignored)} finding(s) ignored by configuration"
                          + (":" if verbose else " (use -v to list them)")))
        if verbose:
            for i in report.ignored:
                out.append(c(DIM, f"  - {i.finding.title} ({i.reason or 'no reason given'}, {i.source})"))
    if verbose and report.not_checked:
        out.append(c(DIM, "Not checked:"))
        for rule, why in report.not_checked.items():
            out.append(c(DIM, f"  - {rule}: {why}"))
    skipped = report.project.skipped
    if skipped:
        out.append(c(DIM, "Skipped: " + ", ".join(f"{n} {why}" for why, n in skipped.items())))
    return "\n".join(out).rstrip() + "\n"


def _md_escape(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ")


def to_markdown(report: Report) -> str:
    out = [f"## srcsight · `{report.project.root}`", "", f"{summary_line(report)}  ", f"**{counts_line(report)}**", ""]
    if not report.findings:
        out.append("No findings. 🎉")
    for category in CATEGORIES:
        items = [f for f in report.findings if RULE_DOCS[f.rule].category == category]
        if not items:
            continue
        out += [f"### {category.capitalize()}", ""]
        for rule, group in _by_rule(items).items():
            out += [f"**{RULE_DOCS[rule].heading}** ({len(group)}, `{rule}`)", "",
                    "| | Finding | Where | Confidence |", "|---|---|---|---|"]
            for f in group:
                icon = {"high": "🔴", "medium": "🟠", "low": "🟡", "info": "⚪"}[f.severity]
                out.append(f"| {icon} | {_md_escape(f.title)} | `{_loc(f)}` | {f.confidence} |")
            out.append("")
    if report.ignored:
        out.append(f"<sub>{len(report.ignored)} finding(s) ignored by configuration.</sub>")
    return "\n".join(out).rstrip() + "\n"


def to_json(report: Report) -> str:
    data = report.to_dict()
    data["version"] = __version__
    return json.dumps(data, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------- HTML


def html_payload(report: Report) -> dict:
    p = report.project
    finding_index: dict[str, list[int]] = defaultdict(list)
    for i, f in enumerate(report.findings):
        for path in dict.fromkeys(f.files or ([f.file] if f.file else [])):
            finding_index[path].append(i)
    unused = defaultdict(set)
    for f in report.findings:
        if f.rule == "unused-export" and f.subject:
            unused[f.file].add(f.subject.rsplit(":", 1)[-1])
    nodes = []
    for sf in p.files:
        m = report.metrics.get(sf.path, {})
        nodes.append({
            "id": sf.path,
            "language": sf.language,
            "lines": sf.lines,
            "entry": sf.entry_reason if sf.entry else None,
            "fan_in": m.get("fan_in", 0),
            "fan_out": m.get("fan_out", 0),
            "blast": m.get("blast", 0),
            "exports": [{"name": s.name, "kind": s.kind, "line": s.line, "unused": s.name in unused[sf.path]}
                        for s in sf.exports],
            "packages": sorted({i.package for i in sf.imports if i.package}),
            "broken": [i.spec for i in sf.imports if not i.target and i.local],
            "findings": finding_index.get(sf.path, []),
            "error": sf.parse_error,
        })
    uncalled = {(f.file, f.line, f.subject) for f in report.findings if f.rule == "uncalled-route"}
    return {
        "version": __version__,
        "project": p.root,
        "nodes": nodes,
        "edges": [{"source": e.source, "target": e.target, "names": e.names, "kind": e.kind} for e in report.edges],
        "findings": [{**f.__dict__, "category": RULE_DOCS[f.rule].category} for f in report.findings],
        "rules": {k: {"heading": v.heading, "category": v.category} for k, v in RULE_DOCS.items()},
        "routes": [{**r.__dict__, "called": (r.file, r.line, f"{r.method} {r.path}") not in uncalled}
                   for r in p.routes],
        "has_clients": bool(p.client_calls),
        "ports": [x.__dict__ for x in p.ports],
        "env_defined": sorted({e.name for e in p.env_defined}),
        "env_read": sorted({e.name for e in p.env_read}),
        "ignored": len(report.ignored),
        "not_checked": report.not_checked,
        "summary": {"files": len(p.files), "edges": len(report.edges), "counts": report.counts()},
    }


def to_html(report: Report) -> str:
    static = resource_files("srcsight") / "static"
    template = (static / "template.html").read_text(encoding="utf-8")
    vendor = "\n".join(
        (static / "vendor" / name).read_text(encoding="utf-8")
        for name in ("cytoscape.min.js", "layout-base.js", "cose-base.js", "cytoscape-fcose.js")
    )
    data = json.dumps(html_payload(report), ensure_ascii=False).replace("</", "<\\/")
    head, rest = template.split("/*__VENDOR__*/", 1)
    middle, tail = rest.split("__DATA__", 1)
    head = head.replace("__TITLE__", html.escape(f"srcsight · {report.project.root}"))
    return head + vendor.replace("</script", "<\\/script") + middle + data + tail
