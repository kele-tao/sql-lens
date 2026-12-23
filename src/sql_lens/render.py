"""Terminal, HTML, Markdown and GitHub-annotation rendering for sql-lens reports.

The terminal renderer is the default output: colour only when stdout is a TTY
or FORCE_COLOR is set, so piped output stays diffable and CI logs stay readable.
Box-drawing glyphs are picked per output encoding (``glyphs_for``) so a legacy
code page never turns a finished report into a UnicodeEncodeError.

The HTML renderer emits a single self-contained file with no external assets:
theme toggle, severity filter, live search and click-to-filter rule bars are a
few dozen lines of inline JavaScript.
"""

from __future__ import annotations

import html
import os
import sys
from collections.abc import Sequence

from .model import Finding, Severity

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
DIM = "\x1b[2m"
RED = "\x1b[31m"
GREEN = "\x1b[32m"
YELLOW = "\x1b[33m"
BLUE = "\x1b[34m"
MAGENTA = "\x1b[35m"
CYAN = "\x1b[36m"
GREY = "\x1b[90m"

BT = chr(96)

RULE_WIDTH = 96
BAR_WIDTH = 14
INDENT = " " * 10

SEVERITY_COLOUR = {
    Severity.ERROR: RED,
    Severity.WARNING: YELLOW,
    Severity.INFO: BLUE,
}

SEVERITY_LABEL = {
    Severity.ERROR: "error",
    Severity.WARNING: "warn",
    Severity.INFO: "info",
}

GRADE_COLOUR = {"A": GREEN, "B": CYAN, "C": YELLOW, "D": YELLOW, "F": RED}

# Pretty glyphs for terminals that can carry them, and a pure-ASCII fallback
# for legacy code pages (cp1252, ascii). ``glyphs_for`` picks between the two.
FANCY_GLYPHS = {
    "rule": "\u2500",  # box drawing horizontal
    "full": "\u2588",  # full block
    "empty": "\u2591",  # light shade
    "hint": "\u21b3",  # down-right arrow
    "ok": "\u2713",  # check mark
    "sep": "\u00b7",  # middle dot
    "pipe": "\u2502",  # vertical bar
    "times": "\u00d7",  # multiplication sign
}

ASCII_GLYPHS = {
    "rule": "-",
    "full": "#",
    "empty": ".",
    "hint": "->",
    "ok": "[ok]",
    "sep": "-",
    "pipe": "|",
    "times": "x",
}


def glyphs_for(encoding: str | None) -> dict[str, str]:
    """Return the prettiest glyph set *encoding* can actually encode.

    Each glyph falls back on its own: GBK can draw a box-drawing rule and block
    bars but has no down-right arrow, and a report must never die on a
    ``UnicodeEncodeError`` just because it was piped into a legacy code page.
    """
    enc = encoding or "ascii"
    out: dict[str, str] = {}
    for key, fancy in FANCY_GLYPHS.items():
        try:
            fancy.encode(enc)
        except (UnicodeEncodeError, LookupError):
            out[key] = ASCII_GLYPHS[key]
        else:
            out[key] = fancy
    return out


def colour_enabled(stream=None) -> bool:
    """True when ANSI colour should be written to *stream*."""
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    try:
        return bool(stream.isatty())
    except (AttributeError, ValueError):
        return False


class Palette:
    """Tiny helper so renderers never concatenate raw escapes by hand.

    Width padding is always applied *before* painting: an escape sequence counts
    towards ``len()`` and would otherwise break every column after it.
    """

    def __init__(self, enabled: bool, glyphs: dict[str, str] | None = None) -> None:
        self.enabled = enabled
        self.glyphs = glyphs or glyphs_for(getattr(sys.stdout, "encoding", None))

    def paint(self, text: str, *codes: str) -> str:
        if not self.enabled or not codes:
            return text
        return "".join(codes) + text + RESET

    def bold(self, text: str) -> str:
        return self.paint(text, BOLD)

    def dim(self, text: str) -> str:
        return self.paint(text, DIM)

    def severity(self, severity: Severity) -> str:
        label = SEVERITY_LABEL[severity].upper().ljust(5)
        return self.paint(label, BOLD, SEVERITY_COLOUR[severity])

    def grade(self, grade: str) -> str:
        return self.paint(grade, BOLD, GRADE_COLOUR.get(grade, GREY))


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else (plural or singular + "s")


def _rule(palette: Palette, width: int = RULE_WIDTH) -> str:
    """A dim horizontal rule that separates the header and the verdict."""
    return palette.dim("  " + palette.glyphs["rule"] * width)


def _bar(
    value: int,
    peak: int,
    palette: Palette,
    colour: str = CYAN,
    width: int = BAR_WIDTH,
) -> str:
    """A fixed-width proportional bar: filled blocks plus light shade."""
    filled = 0 if peak <= 0 or value <= 0 else min(width, max(1, round(value / peak * width)))
    glyphs = palette.glyphs
    return palette.paint(
        glyphs["full"] * filled + glyphs["empty"] * (width - filled), colour
    )


def _severity_tally(findings: Sequence[Finding]) -> str:
    """Compact ``4W 2I`` tally; zero counts are omitted."""
    parts = []
    for severity, tag in ((Severity.ERROR, "E"), (Severity.WARNING, "W"), (Severity.INFO, "I")):
        count = sum(1 for f in findings if f.severity == severity)
        if count:
            parts.append(f"{count}{tag}")
    return " ".join(parts)


def _rule_table(findings: Sequence[Finding], palette: Palette) -> list[str]:
    """A per-rule summary: code, severity, count, share bar, rule name."""
    counts: dict[str, list[Finding]] = {}
    for f in findings:
        counts.setdefault(f.rule, []).append(f)
    peak = max(len(group) for group in counts.values())
    lines = [palette.bold("  by rule")]
    lines.append(
        palette.dim(
            "  "
            + "code".ljust(7)
            + "severity".ljust(9)
            + "count".rjust(5)
            + "  "
            + "share".ljust(BAR_WIDTH)
            + "  rule"
        )
    )
    for code in sorted(counts):
        group = counts[code]
        first = group[0]
        lines.append(
            "  "
            + palette.paint(code.ljust(7), BOLD, CYAN)
            + palette.paint(SEVERITY_LABEL[first.severity].ljust(9), SEVERITY_COLOUR[first.severity])
            + palette.bold(str(len(group)).rjust(5))
            + "  "
            + _bar(len(group), peak, palette)
            + "  "
            + first.title
        )
    return lines


def render_text(report, color: bool | None = None, glyphs: dict[str, str] | None = None) -> str:
    """Render a LintReport for a terminal."""
    if color is None:
        color = colour_enabled()
    p = Palette(color, glyphs)
    g = p.glyphs
    out: list[str] = []
    files = report.files or ["<stdin>"]
    lines_scanned = report.lines_scanned
    out.append(
        p.bold(
            f"sql-lens lint {g['sep']} {len(files)} {_plural(len(files), 'file')} "
            f"{g['sep']} {lines_scanned} {_plural(lines_scanned, 'line')}"
        )
    )
    out.append(_rule(p))
    for err in report.parse_errors:
        out.append(
            p.paint("  parse error  ", RED, BOLD)
            + f"{err['path']}:{err['line']}:{err['column']}  {err['message']}"
        )

    if not report.findings:
        out.append("")
        if report.parse_errors:
            out.append(p.paint("  no lint findings in the statements that parsed", YELLOW, BOLD))
        else:
            out.append(
                p.paint(f"  {g['ok']} clean: no findings", GREEN, BOLD)
                + p.dim(f"  ({len(report.rules_enabled)} rules, {lines_scanned} lines)")
            )
        return "\n".join(out) + "\n"

    groups: dict[str, list[Finding]] = {}
    for f in report.findings:
        groups.setdefault(f.path, []).append(f)

    for path, group in groups.items():
        tally = _severity_tally(group)
        meta = f"{g['sep']} {len(group)} {_plural(len(group), 'finding')}"
        if tally:
            meta = f"{meta}  {tally}"
        out.append("")
        out.append(f"  {p.bold(path)}  {p.dim(meta)}")
        for f in group:
            location = f"{f.line}:{f.col}"
            out.append(
                f"  {p.paint(location.ljust(7), GREY)} {p.severity(f.severity)}  "
                f"{p.paint(f.rule, BOLD, MAGENTA)}  {f.message}"
            )
            if f.snippet:
                gutter = f"{f.line:>4} {g['pipe']} "
                out.append(p.paint(INDENT + gutter + f.snippet, GREY))
            if f.hint:
                out.append(
                    p.paint(f"{INDENT}{g['hint']} hint: ", CYAN, BOLD) + p.paint(f.hint, CYAN)
                )

    out.append("")
    out.extend(_rule_table(report.findings, p))
    out.append("")
    out.append(_rule(p))
    errors = report.count(Severity.ERROR)
    warnings = report.count(Severity.WARNING)
    infos = report.count(Severity.INFO)
    summary = (
        f"{errors} {_plural(errors, 'error')}, "
        f"{warnings} {_plural(warnings, 'warning')}, "
        f"{infos} info"
    )
    verdict = p.paint("FAIL", RED, BOLD) if report.failed() else p.paint("PASS", GREEN, BOLD)
    out.append(
        f"  {p.bold('result')}   {verdict}   {summary}   "
        + p.dim(f"(fail-on {report.fail_on.value})")
    )
    return "\n".join(out) + "\n"


def render_plan_text(analysis, color: bool | None = None, glyphs: dict[str, str] | None = None) -> str:
    """Render a PlanAnalysis for a terminal."""
    if color is None:
        color = colour_enabled()
    p = Palette(color, glyphs)
    g = p.glyphs
    out: list[str] = []
    out.append(
        p.bold(
            f"sql-lens plan {g['sep']} {analysis.node_count} plan "
            f"{_plural(analysis.node_count, 'node')} {g['sep']} "
            f"exec {analysis.execution_time:.2f} ms {g['sep']} "
            f"plan {analysis.planning_time:.2f} ms"
        )
    )
    out.append(_rule(p))
    if not analysis.findings:
        out.append("")
        out.append(p.paint(f"  {g['ok']} clean: no plan problems detected", GREEN, BOLD))
    for f in analysis.findings:
        out.append("")
        out.append(
            f"  {p.severity(f.severity)}  {p.paint(f.code, BOLD, MAGENTA)}  {p.bold(f.title)}"
        )
        out.append(f"  {INDENT}{f.message}")
        if f.hint:
            out.append(p.paint(f"  {INDENT}{g['hint']} hint: ", CYAN, BOLD) + p.paint(f.hint, CYAN))
    if analysis.suggestions:
        out.append("")
        out.append(p.bold("  suggested indexes"))
        for i, s in enumerate(analysis.suggestions, start=1):
            out.append(f"  {p.paint(str(i) + '.', CYAN, BOLD)} {p.paint(s.ddl, GREEN, BOLD)}")
            out.append(f"     {p.dim(s.reason)}")
    out.append("")
    out.append(_rule(p))
    errors = analysis.count(Severity.ERROR)
    warnings = analysis.count(Severity.WARNING)
    verdict = p.paint("FAIL", RED, BOLD) if analysis.has_blockers() else p.paint("PASS", GREEN, BOLD)
    out.append(
        f"  {p.bold('result')}   {verdict}   {len(analysis.findings)} "
        f"{_plural(len(analysis.findings), 'finding')} ({errors} errors, {warnings} warnings)"
    )
    return "\n".join(out) + "\n"


def render_complexity_text(report, color: bool | None = None, glyphs: dict[str, str] | None = None) -> str:
    """Render a ComplexityReport for a terminal."""
    if color is None:
        color = colour_enabled()
    p = Palette(color, glyphs)
    g = p.glyphs
    out: list[str] = [
        p.bold(f"sql-lens complexity {g['sep']} {report.path}"),
        _rule(p),
    ]
    if not report.queries:
        out.append("")
        out.append(p.dim("  no statements found"))
        return "\n".join(out) + "\n"
    for query in report.queries:
        out.append("")
        out.append(
            f"  {p.bold(query.label)}   {p.dim('score')} {p.bold(str(query.score))}   "
            f"{p.dim('grade')} {p.grade(query.grade)}"
        )
        rows = query.breakdown()
        if not rows:
            out.append(f"    {p.dim('no complexity signals')}")
            continue
        width = max(len(name) for name, _, _ in rows)
        peak = max(points for _, _, points in rows)
        for name, count, points in rows:
            out.append(
                f"    {name.ljust(width)}  {count:>3} {g['times']}  = {points:>3}  "
                + _bar(points, peak, p)
            )
    out.append("")
    out.append(_rule(p))
    total = report.total_score
    out.append(
        f"  {p.bold('worst grade')}  {p.grade(report.grade)}   "
        + p.dim(f"total score {total} across {len(report.queries)} statements")
    )
    return "\n".join(out) + "\n"


def render_rules_text(rules, color: bool | None = None, glyphs: dict[str, str] | None = None) -> str:
    """Render the rule reference (``sql-lens rules``) for a terminal."""
    if color is None:
        color = colour_enabled()
    p = Palette(color, glyphs)
    g = p.glyphs
    out = [p.bold(f"sql-lens rules {g['sep']} {len(rules)} rules"), _rule(p)]
    out.append(p.dim(f"  {'code'.ljust(7)}{'severity'.ljust(10)}{'rule'.ljust(26)}summary"))
    for r in rules:
        out.append(
            "  "
            + p.paint(r.code.ljust(7), BOLD, CYAN)
            + p.paint(r.severity.value.ljust(10), SEVERITY_COLOUR[r.severity])
            + p.paint(r.name.ljust(26), BOLD)
            + r.summary
        )
    out.append("")
    out.append(p.dim(f"{len(rules)} rules. Run 'sql-lens rules --format markdown' for the README table."))
    return "\n".join(out) + "\n"


def render_dialects_text(
    dialects, color: bool | None = None, glyphs: dict[str, str] | None = None
) -> str:
    """Render the dialect table (``sql-lens dialects``) for a terminal."""
    if color is None:
        color = colour_enabled()
    p = Palette(color, glyphs)
    g = p.glyphs
    out = [p.bold(f"sql-lens dialects {g['sep']} {len(dialects)} dialects"), _rule(p)]
    out.append(p.dim(f"  {'name'.ljust(11)}{'label'.ljust(20)}{'row limit'.ljust(14)}notes"))
    for name, dialect in dialects.items():
        out.append(
            "  "
            + p.paint(name.ljust(11), BOLD, CYAN)
            + dialect.label.ljust(20)
            + p.paint(dialect.limit_style.ljust(14), GREEN)
            + p.dim(", ".join(dialect.notes))
        )
    return "\n".join(out) + "\n"


# --------------------------------------------------------------------------- #
# Machine-readable formats: Markdown and GitHub Actions annotations
# --------------------------------------------------------------------------- #


def _gh_escape(text: str) -> str:
    """Workflow-command data escaping: %, CR and LF."""
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _gh_prop(text: str) -> str:
    """Workflow-command property escaping: also ',' and ':'."""
    return _gh_escape(text).replace(":", "%3A").replace(",", "%2C")


_GH_LEVEL = {
    Severity.ERROR: "error",
    Severity.WARNING: "warning",
    Severity.INFO: "notice",
}


def render_github_lint(report) -> str:
    """Render a LintReport as GitHub Actions workflow commands.

    Each finding becomes ``::error file=...,line=...,col=...,title=...::message``
    so a CI run annotates the exact line in the pull request diff without any
    extra action or upload step.
    """
    lines: list[str] = []
    for err in report.parse_errors:
        props = (
            f"file={_gh_prop(err['path'])},line={err['line']},col={err['column']},"
            f"title={_gh_prop('sql-lens parse error')}"
        )
        lines.append(f"::error {props}::{_gh_escape(err['message'])}")
    for f in report.findings:
        props = (
            f"file={_gh_prop(f.path)},line={f.line},col={f.col},"
            f"title={_gh_prop(f.rule + ' ' + f.title)}"
        )
        message = f.message + (" Hint: " + f.hint if f.hint else "")
        lines.append(f"::{_GH_LEVEL[f.severity]} {props}::{_gh_escape(message)}")
    return "\n".join(lines) + ("\n" if lines else "")


def render_github_plan(analysis) -> str:
    """Render a PlanAnalysis as GitHub Actions workflow commands."""
    lines: list[str] = []
    for f in analysis.findings:
        title = _gh_prop(f"{f.code} {f.title}")
        props = f"title={title}"
        # f.path is the tree path inside the plan; the annotation must point at
        # the plan document itself, which is analysis.path.
        if analysis.path:
            props = f"file={_gh_prop(analysis.path)},{props}"
        message = f.message + (" Hint: " + f.hint if f.hint else "")
        lines.append(f"::{_GH_LEVEL[f.severity]} {props}::{_gh_escape(message)}")
    return "\n".join(lines) + ("\n" if lines else "")


def render_markdown(report) -> str:
    """Render a LintReport as a Markdown table (for PR comments)."""
    lines = [
        "| rule | severity | location | finding |",
        "| --- | --- | --- | --- |",
    ]
    for f in report.findings:
        message = f.message.replace("|", "\\|")
        rule = BT + f.rule + BT
        where = BT + f"{f.path}:{f.line}:{f.col}" + BT
        lines.append(f"| {rule} | {f.severity.value} | {where} | {message} |")
    if not report.findings:
        lines.append("| - | - | - | clean: no findings |")
    return "\n".join(lines) + "\n"


def render_plan_markdown(analysis) -> str:
    """Render a PlanAnalysis as a Markdown table (for PR comments)."""
    lines = [
        "| code | severity | plan finding | detail |",
        "| --- | --- | --- | --- |",
    ]
    for f in analysis.findings:
        detail = f.message.replace("|", "\\|")
        if f.hint:
            detail = detail + " Hint: " + f.hint.replace("|", "\\|")
        lines.append(f"| {BT}{f.code}{BT} | {f.severity.value} | {f.title} | {detail} |")
    if not analysis.findings:
        lines.append("| - | - | clean | no plan problems detected |")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# Self-contained HTML report
# --------------------------------------------------------------------------- #

HTML_STYLE = """
:root {
  --bg: #0a0e17; --bg-2: #0d1220; --panel: #101828; --panel-2: #0c1322;
  --line: #1c2637; --line-2: #141d2c;
  --fg: #dbe3ee; --muted: #8fa0b8; --faint: #64748b;
  --accent: #22d3ee; --violet: #c084fc;
  --err: #ff7b7b; --warn: #fbbf24; --info: #7cc4fb; --ok: #4ade80;
  --err-bg: rgba(255, 123, 123, .14); --warn-bg: rgba(251, 191, 36, .13);
  --info-bg: rgba(124, 196, 251, .14);
  --shadow: 0 12px 32px rgba(0, 0, 0, .35);
  --mono: ui-monospace, "Cascadia Mono", "SFMono-Regular", Consolas, "Liberation Mono", monospace;
  color-scheme: dark;
}
html[data-theme="light"] {
  --bg: #f5f7fb; --bg-2: #edf1f7; --panel: #ffffff; --panel-2: #f6f8fc;
  --line: #d9e2ee; --line-2: #e8eef6;
  --fg: #1a2333; --muted: #56657b; --faint: #7c8ba1;
  --accent: #0e7490; --violet: #7c3aed;
  --err: #dc2626; --warn: #b45309; --info: #1d4ed8; --ok: #15803d;
  --err-bg: rgba(220, 38, 38, .10); --warn-bg: rgba(180, 83, 9, .11);
  --info-bg: rgba(29, 78, 216, .10);
  --shadow: 0 10px 28px rgba(15, 23, 42, .08);
  color-scheme: light;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; }
body {
  background: radial-gradient(1100px 520px at 8% -12%, rgba(34, 211, 238, .10), transparent 62%), var(--bg);
  color: var(--fg);
  font: 15px/1.6 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  -webkit-font-smoothing: antialiased;
}
.bar {
  position: sticky; top: 0; z-index: 20;
  display: flex; align-items: center; justify-content: space-between; gap: 16px;
  padding: 11px 28px; background: var(--panel);
  border-bottom: 1px solid var(--line);
}
.brand { display: flex; align-items: baseline; gap: 10px; font-size: 17px; }
.brand .logo { font-weight: 800; letter-spacing: -.015em; }
.brand .logo em { color: var(--accent); font-style: normal; }
.brand .crumb { color: var(--muted); font-size: 13px; font-weight: 500; }
.bar-right { display: flex; align-items: center; gap: 10px; }
.verdict { font-weight: 800; font-size: 13px; letter-spacing: .06em; padding: 3px 12px; border-radius: 999px; }
.verdict.pass { color: var(--ok); background: rgba(74, 222, 128, .14); }
.verdict.fail { color: var(--err); background: var(--err-bg); }
.icon-btn {
  appearance: none; border: 1px solid var(--line); background: var(--panel-2); color: var(--muted);
  width: 32px; height: 32px; border-radius: 9px; font-size: 15px; cursor: pointer; line-height: 1;
}
.icon-btn:hover { color: var(--fg); border-color: var(--faint); }
.wrap { max-width: 1180px; margin: 0 auto; padding: 22px 28px 56px; }
.meta { color: var(--muted); font-size: 13px; }
.cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 14px; margin: 16px 0 14px; }
.card {
  background: var(--panel); border: 1px solid var(--line); border-radius: 14px;
  padding: 13px 18px 15px; box-shadow: var(--shadow); min-width: 0;
}
.card .label { display: block; font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: var(--muted); font-weight: 700; }
.card strong { display: block; font-size: 28px; line-height: 1.3; font-weight: 800; font-variant-numeric: tabular-nums; }
.card .sub { display: block; color: var(--faint); font-size: 12px; }
.card.verdict-card.pass { border-color: rgba(74, 222, 128, .45); }
.card.verdict-card.fail { border-color: rgba(255, 123, 123, .5); }
.card .v-pass { color: var(--ok); } .card .v-fail { color: var(--err); }
.card .c-error { color: var(--err); } .card .c-warn { color: var(--warn); } .card .c-info { color: var(--info); }
.mix { display: flex; height: 10px; border-radius: 999px; overflow: hidden; background: var(--panel); border: 1px solid var(--line); }
.mix i { display: block; height: 100%; }
.mix i.error { background: var(--err); } .mix i.warning { background: var(--warn); }
.mix i.info { background: var(--info); } .mix i.ok { background: var(--ok); }
.panel {
  background: var(--panel); border: 1px solid var(--line); border-radius: 14px;
  margin: 18px 0; box-shadow: var(--shadow); overflow: hidden;
}
.panel h2 {
  margin: 0; padding: 13px 20px; font-size: 12px; text-transform: uppercase; letter-spacing: .09em;
  color: var(--muted); border-bottom: 1px solid var(--line);
  display: flex; align-items: baseline; gap: 10px;
}
.panel h2 .tip { text-transform: none; letter-spacing: 0; font-weight: 500; color: var(--faint); font-size: 12px; }
.rules { list-style: none; margin: 0; padding: 6px 8px; }
.rule-row {
  display: grid; grid-template-columns: 64px 72px minmax(120px, 1fr) 180px 36px;
  align-items: center; gap: 12px; padding: 8px 12px; border-radius: 10px; cursor: pointer;
}
.rule-row:hover, .rule-row:focus-visible { background: var(--panel-2); outline: none; }
.rule-row.selected { background: var(--panel-2); box-shadow: inset 0 0 0 1px var(--accent); }
.code { font-family: var(--mono); font-weight: 700; color: var(--violet); font-size: 13px; }
.rule-name { color: var(--muted); font-size: 12.5px; font-family: var(--mono); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.track { height: 8px; border-radius: 999px; background: var(--bg-2); overflow: hidden; }
.track i { display: block; height: 100%; border-radius: 999px; background: linear-gradient(90deg, var(--accent), var(--violet)); }
.n { text-align: right; font-weight: 700; font-variant-numeric: tabular-nums; }
.sev {
  display: inline-block; min-width: 68px; text-align: center; padding: 2px 8px;
  border-radius: 999px; font-size: 11px; font-weight: 800; letter-spacing: .05em;
}
.sev.error { background: var(--err-bg); color: var(--err); }
.sev.warning { background: var(--warn-bg); color: var(--warn); }
.sev.info { background: var(--info-bg); color: var(--info); }
.toolbar { display: flex; flex-wrap: wrap; gap: 12px; align-items: center; padding: 13px 20px; border-bottom: 1px solid var(--line); }
.chips { display: flex; gap: 8px; flex-wrap: wrap; }
.chip {
  appearance: none; border: 1px solid var(--line); background: var(--panel-2); color: var(--muted);
  padding: 6px 12px; border-radius: 999px; font: inherit; font-size: 13px; font-weight: 600;
  cursor: pointer; display: inline-flex; gap: 6px; align-items: center;
}
.chip b { font-variant-numeric: tabular-nums; }
.chip:hover { color: var(--fg); border-color: var(--faint); }
.chip.active { background: var(--accent); border-color: var(--accent); color: #04121a; }
html[data-theme="light"] .chip.active { color: #ffffff; }
.search { flex: 1; min-width: 200px; }
.search input {
  width: 100%; padding: 8px 12px; border-radius: 10px; border: 1px solid var(--line);
  background: var(--bg-2); color: var(--fg); font: inherit; font-size: 13px;
}
.search input::placeholder { color: var(--faint); }
.search input:focus { outline: 2px solid var(--accent); outline-offset: 1px; }
.ghost {
  appearance: none; background: transparent; border: 1px solid var(--line); color: var(--muted);
  border-radius: 10px; padding: 7px 12px; font: inherit; font-size: 13px; cursor: pointer;
}
.ghost:hover { color: var(--fg); border-color: var(--faint); }
.status { display: flex; justify-content: space-between; gap: 12px; padding: 9px 20px; color: var(--muted); font-size: 12px; border-bottom: 1px solid var(--line-2); }
.status #active-rule { color: var(--accent); font-family: var(--mono); }
.table-wrap { overflow-x: auto; }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th {
  position: sticky; top: 0; text-align: left; padding: 9px 14px; background: var(--panel-2);
  color: var(--muted); font-size: 11px; letter-spacing: .08em; text-transform: uppercase;
  border-bottom: 1px solid var(--line); white-space: nowrap;
}
td { padding: 12px 14px; border-bottom: 1px solid var(--line-2); vertical-align: top; }
tbody tr.finding:hover td { background: var(--panel-2); }
tr[hidden] { display: none !important; }
.c-rule { white-space: nowrap; }
.c-rule .code { display: block; }
.rule-sub { display: block; color: var(--faint); font-size: 11.5px; font-family: var(--mono); }
.loc { font-family: var(--mono); font-size: 12.5px; color: var(--muted); white-space: nowrap; }
.msg .text { color: var(--fg); }
.snip {
  font-family: var(--mono); font-size: 12.5px; color: var(--muted); background: var(--bg-2);
  border-left: 2px solid var(--line); padding: 5px 10px; margin-top: 6px;
  border-radius: 0 6px 6px 0; white-space: pre-wrap; word-break: break-word;
}
.snip .ln { color: var(--faint); margin-right: 8px; user-select: none; }
.fix { margin-top: 6px; color: var(--accent); font-size: 12.5px; }
.fix .arrow { font-weight: 700; margin-right: 6px; }
.empty td { color: var(--ok); font-weight: 600; }
.parse-errors { list-style: none; margin: 0; padding: 8px 12px 14px; }
.parse-errors li { padding: 6px 8px; color: var(--muted); }
.parse-errors .loc { color: var(--err); margin-right: 10px; }
.foot { margin-top: 26px; color: var(--faint); font-size: 12px; text-align: center; }
.arrow { font-weight: 700; }
@media (max-width: 720px) {
  .bar, .wrap { padding-left: 16px; padding-right: 16px; }
  .rule-row { grid-template-columns: 60px 68px 1fr 36px; }
  .rule-row .track { display: none; }
}
@media print {
  .bar { position: static; } .toolbar, .ghost, .icon-btn, .chip { display: none !important; }
  body { background: #fff; } .panel, .card { box-shadow: none; }
}
"""

HTML_SCRIPT = """
(function () {
  "use strict";
  var root = document.documentElement;
  var themeBtn = document.getElementById("theme");
  function preferred() {
    try {
      var saved = localStorage.getItem("sql-lens-theme");
      if (saved === "light" || saved === "dark") return saved;
    } catch (e) { /* storage can be blocked on file:// */ }
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  }
  function applyTheme(name) { root.setAttribute("data-theme", name); }
  applyTheme(preferred());
  if (themeBtn) {
    themeBtn.addEventListener("click", function () {
      var next = root.getAttribute("data-theme") === "light" ? "dark" : "light";
      applyTheme(next);
      try { localStorage.setItem("sql-lens-theme", next); } catch (e) { /* ignore */ }
    });
  }

  var rows = Array.prototype.slice.call(document.querySelectorAll("tr.finding"));
  if (!rows.length) return;
  var chips = Array.prototype.slice.call(document.querySelectorAll(".chip"));
  var ruleRows = Array.prototype.slice.call(document.querySelectorAll(".rule-row"));
  var input = document.getElementById("q");
  var shown = document.getElementById("shown");
  var active = document.getElementById("active-rule");
  var clearBtn = document.getElementById("clear");
  var total = rows.length;
  var state = { sev: "all", rule: "", query: "" };

  function apply() {
    var visible = 0;
    rows.forEach(function (row) {
      var okSev = state.sev === "all" || row.getAttribute("data-severity") === state.sev;
      var okRule = !state.rule || row.getAttribute("data-rule") === state.rule;
      var okQuery = !state.query || row.textContent.toLowerCase().indexOf(state.query) !== -1;
      if (okSev && okRule && okQuery) {
        row.removeAttribute("hidden");
        visible++;
      } else {
        row.setAttribute("hidden", "");
      }
    });
    if (shown) shown.textContent = "Showing " + visible + " of " + total + " findings";
    if (active) active.textContent = state.rule ? "rule " + state.rule : "";
    if (clearBtn) clearBtn.hidden = !(state.rule || state.query || state.sev !== "all");
    chips.forEach(function (chip) {
      var on = chip.getAttribute("data-sev") === state.sev;
      chip.classList.toggle("active", on);
      chip.setAttribute("aria-pressed", on ? "true" : "false");
    });
    ruleRows.forEach(function (row) {
      row.classList.toggle("selected", row.getAttribute("data-rule") === state.rule);
    });
  }
  function reset() {
    state = { sev: "all", rule: "", query: "" };
    if (input) input.value = "";
    apply();
  }
  function setRule(rule) {
    state.rule = state.rule === rule ? "" : rule;
    apply();
  }
  chips.forEach(function (chip) {
    chip.addEventListener("click", function () { state.sev = chip.getAttribute("data-sev"); apply(); });
  });
  ruleRows.forEach(function (row) {
    var rule = row.getAttribute("data-rule");
    row.addEventListener("click", function () { setRule(rule); });
    row.addEventListener("keydown", function (ev) {
      if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); setRule(rule); }
    });
  });
  if (input) {
    input.addEventListener("input", function () { state.query = input.value.trim().toLowerCase(); apply(); });
  }
  if (clearBtn) clearBtn.addEventListener("click", reset);
  document.addEventListener("keydown", function (ev) {
    if (ev.key === "/" && input && document.activeElement !== input) { ev.preventDefault(); input.focus(); }
    if (ev.key === "Escape") reset();
  });
  apply();
})();
"""


def _html_rule_rows(report, esc) -> str:
    """The per-rule bar list; each row is a click target that filters the table."""
    counts: dict[str, list[Finding]] = {}
    for f in report.findings:
        counts.setdefault(f.rule, []).append(f)
    if not counts:
        return ""
    peak = max(len(group) for group in counts.values())
    rows: list[str] = []
    for code in sorted(counts):
        group = counts[code]
        first = group[0]
        pct = 0 if peak <= 0 else round(len(group) / peak * 100)
        sev = first.severity.value
        rows.append(
            f'<li class="rule-row" data-rule="{esc(code)}" data-severity="{sev}" '
            f'role="button" tabindex="0" aria-label="Filter by {esc(code)} {esc(first.title)}">'
            f'<span class="code">{esc(code)}</span>'
            f'<span class="sev {sev}">{sev.upper()}</span>'
            f'<span class="rule-name">{esc(first.title)}</span>'
            f'<span class="track"><i style="width: {pct}%"></i></span>'
            f'<span class="n">{len(group)}</span>'
            "</li>"
        )
    return (
        '<section class="panel">'
        '<h2>Findings by rule <span class="tip">click a row to filter the table</span></h2>'
        '<ul class="rules">' + "".join(rows) + "</ul></section>"
    )


def _html_finding_rows(report, esc) -> str:
    rows: list[str] = []
    for f in report.findings:
        detail = ""
        if f.snippet:
            detail += (
                f'<div class="snip"><span class="ln">{f.line} \u2502</span>'
                f"{esc(f.snippet)}</div>"
            )
        if f.hint:
            detail += f'<div class="fix"><span class="arrow">\u21b3</span>hint: {esc(f.hint)}</div>'
        rows.append(
            f'<tr class="finding" data-severity="{f.severity.value}" data-rule="{esc(f.rule)}">'
            f'<td class="c-rule"><span class="code">{esc(f.rule)}</span>'
            f'<span class="rule-sub">{esc(f.title)}</span></td>'
            f'<td><span class="sev {f.severity.value}">{f.severity.value.upper()}</span></td>'
            f'<td class="loc">{esc(f.path)}:{f.line}:{f.col}</td>'
            f'<td class="msg"><div class="text">{esc(f.message)}</div>{detail}</td>'
            "</tr>"
        )
    if not rows:
        rows.append(
            '<tr class="empty"><td colspan="4">clean: no findings</td></tr>'
        )
    return "\n".join(rows)


def render_html(report) -> str:
    """Render a LintReport as one self-contained, interactive HTML document."""
    esc = html.escape
    files = report.files or ["<stdin>"]
    total = report.count()
    sev_counts = {s: report.count(s) for s in Severity}
    verdict = "FAIL" if report.failed() else "PASS"
    verdict_cls = "fail" if verdict == "FAIL" else "pass"

    meta = (
        f"{esc(', '.join(files))} &middot; {report.lines_scanned} lines scanned "
        f"&middot; {len(report.rules_enabled)} rules enabled "
        f"&middot; fail-on {esc(report.fail_on.value)}"
    )

    if total:
        segments = []
        for severity in (Severity.ERROR, Severity.WARNING, Severity.INFO):
            n = sev_counts[severity]
            if n:
                pct = n / total * 100
                segments.append(
                    f'<i class="{severity.value}" style="width: {pct:.2f}%" '
                    f'title="{n} {severity.value}"></i>'
                )
        mix = '<div class="mix" role="img" aria-label="severity mix">' + "".join(segments) + "</div>"
    else:
        mix = (
            '<div class="mix" role="img" aria-label="severity mix">'
            '<i class="ok" style="width: 100%" title="no findings"></i></div>'
        )

    rules_panel = _html_rule_rows(report, esc)

    parse_panel = ""
    if report.parse_errors:
        items = "".join(
            f'<li><span class="loc">{esc(str(e["path"]))}:{e["line"]}:{e["column"]}</span>'
            f"{esc(str(e['message']))}</li>"
            for e in report.parse_errors
        )
        parse_panel = (
            '<section class="panel">'
            '<h2>Parse errors <span class="tip">these files could not be fully parsed</span></h2>'
            f'<ul class="parse-errors">{items}</ul></section>'
        )

    if total:
        chips = "".join(
            f'<button class="chip{ " active" if key == "all" else ""}" type="button" '
            f'data-sev="{key}" aria-pressed="{"true" if key == "all" else "false"}">'
            f"{label} <b>{count}</b></button>"
            for key, label, count in (
                ("all", "All", total),
                ("error", "Errors", sev_counts[Severity.ERROR]),
                ("warning", "Warnings", sev_counts[Severity.WARNING]),
                ("info", "Info", sev_counts[Severity.INFO]),
            )
        )
        toolbar = (
            '<div class="toolbar">'
            f'<div class="chips" role="group" aria-label="Filter by severity">{chips}</div>'
            '<div class="search"><input id="q" type="search" autocomplete="off" '
            'placeholder="Search rule, message or file   (press /)" aria-label="Search findings"></div>'
            '<button id="clear" class="ghost" type="button" hidden>Clear filters</button>'
            "</div>"
            '<div class="status"><span id="shown">Showing '
            f'{total} of {total} findings</span><span id="active-rule"></span></div>'
        )
    else:
        toolbar = ""

    rows_html = _html_finding_rows(report, esc)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>sql-lens report &middot; {verdict} &middot; {total} findings</title>
<style>{HTML_STYLE}</style>
</head>
<body>
<header class="bar">
  <div class="brand"><span class="logo"><em>sql</em>-lens</span><span class="crumb">lint report</span></div>
  <div class="bar-right">
    <span class="verdict {verdict_cls}">{verdict}</span>
    <button id="theme" class="icon-btn" type="button" title="Toggle light / dark theme" aria-label="Toggle light or dark theme">&#9680;</button>
  </div>
</header>
<main class="wrap">
  <div class="meta">{meta}</div>
  <section class="cards">
    <div class="card verdict-card {verdict_cls}"><span class="label">result</span><strong class="v-{verdict_cls}">{verdict}</strong><span class="sub">fail-on {esc(report.fail_on.value)}</span></div>
    <div class="card"><span class="label">errors</span><strong class="c-error">{sev_counts[Severity.ERROR]}</strong></div>
    <div class="card"><span class="label">warnings</span><strong class="c-warn">{sev_counts[Severity.WARNING]}</strong></div>
    <div class="card"><span class="label">info</span><strong class="c-info">{sev_counts[Severity.INFO]}</strong></div>
    <div class="card"><span class="label">scope</span><strong>{len(files)}</strong><span class="sub">{_plural(len(files), 'file')} &middot; {report.lines_scanned} lines</span></div>
  </section>
  {mix}
  {parse_panel}
  {rules_panel}
  <section class="panel">
    <h2>Findings <span class="tip">{len(report.rules_enabled)} rules checked</span></h2>
    {toolbar}
    <div class="table-wrap">
<table>
<thead><tr><th>rule</th><th>severity</th><th>location</th><th>finding</th></tr></thead>
<tbody>
{rows_html}
</tbody>
</table>
    </div>
  </section>
  <div class="foot">Generated by sql-lens &middot; static analysis, no database connection &middot; single self-contained file</div>
</main>
<script>{HTML_SCRIPT}</script>
</body>
</html>
"""


__all__ = [
    "ASCII_GLYPHS",
    "FANCY_GLYPHS",
    "Palette",
    "colour_enabled",
    "glyphs_for",
    "render_complexity_text",
    "render_dialects_text",
    "render_github_lint",
    "render_github_plan",
    "render_html",
    "render_markdown",
    "render_plan_markdown",
    "render_plan_text",
    "render_rules_text",
    "render_text",
]
