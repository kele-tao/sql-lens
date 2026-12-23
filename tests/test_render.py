"""Renderer tests: terminal layout, HTML hooks, GitHub annotations, versioning."""

from __future__ import annotations

import pathlib
import re

from sql_lens import __version__
from sql_lens.complexity import score_text
from sql_lens.lint import LintReport, lint_text
from sql_lens.model import Finding, Severity
from sql_lens.plan import analyse_plan
from sql_lens.render import (
    ASCII_GLYPHS,
    FANCY_GLYPHS,
    glyphs_for,
    render_complexity_text,
    render_github_lint,
    render_github_plan,
    render_html,
    render_plan_markdown,
    render_plan_text,
    render_text,
)

ROOT = pathlib.Path(__file__).resolve().parent.parent
PLAN = ROOT / "examples" / "explain_orders.json"
ANSI = re.compile(r"\x1b\[[0-9;]*m")

CLEAN_SQL = "SELECT id FROM app.users WHERE id = 1 LIMIT 1;"


def _plan_analysis():
    return analyse_plan(PLAN.read_text(encoding="utf-8"), path="examples/explain_orders.json")


# --------------------------------------------------------------------------- #
# Terminal output
# --------------------------------------------------------------------------- #


def test_text_render_has_header_rules_and_hint_arrows():
    report = lint_text("SELECT * FROM app.users", "q.sql")
    out = render_text(report, color=False, glyphs=FANCY_GLYPHS)
    assert out.startswith("sql-lens lint")
    assert "SL001" in out
    assert FANCY_GLYPHS["hint"] + " hint:" in out
    assert out.count(FANCY_GLYPHS["rule"]) >= 3
    assert "by rule" in out


def test_text_render_per_file_tally_and_line_numbers():
    report = lint_text("SELECT * FROM app.users;\nDELETE FROM app.sessions;", "q.sql")
    out = render_text(report, color=False, glyphs=FANCY_GLYPHS)
    assert "2 findings" in out
    assert "1E 1W" in out
    # snippet gutter carries the source line number and a vertical bar
    assert "   1 " + FANCY_GLYPHS["pipe"] + " " in out


def test_text_render_clean_file_uses_check_mark():
    report = lint_text(CLEAN_SQL, "ok.sql")
    out = render_text(report, color=False, glyphs=FANCY_GLYPHS)
    assert "clean: no findings" in out
    assert FANCY_GLYPHS["ok"] in out
    assert "by rule" not in out


def test_text_render_clean_but_unparseable_does_not_claim_clean():
    report = lint_text("SELECT FROM WHERE (", "broken.sql")
    out = render_text(report, color=False, glyphs=FANCY_GLYPHS)
    assert "parse error" in out
    assert "statements that parsed" in out


def test_bars_are_proportional_to_the_peak_count():
    report = lint_text("SELECT * FROM app.users;\nSELECT * FROM app.users;\nDELETE FROM app.t;", "q.sql")
    out = render_text(report, color=False, glyphs=FANCY_GLYPHS)
    lines = [line for line in out.splitlines() if "select-star" in line or "missing-where-dml" in line]
    bars = {line.split()[-1]: line.count(FANCY_GLYPHS["full"]) for line in lines}
    assert bars["select-star"] == 14
    assert 0 < bars["missing-where-dml"] < 14


def test_ascii_glyph_fallback_keeps_output_ascii():
    report = lint_text("SELECT * FROM app.users", "q.sql")
    glyphs = glyphs_for("ascii")
    out = render_text(report, color=False, glyphs=glyphs)
    out.encode("ascii")  # must not raise
    assert glyphs == ASCII_GLYPHS
    assert "-> hint:" in out
    assert "[ok]" in render_text(lint_text(CLEAN_SQL, "ok.sql"), color=False, glyphs=glyphs)


def test_glyph_fallback_is_per_glyph():
    gbk = glyphs_for("gbk")
    # GBK can draw the rule and blocks but has no down-right arrow
    assert gbk["rule"] == FANCY_GLYPHS["rule"]
    assert gbk["full"] == FANCY_GLYPHS["full"]
    assert gbk["hint"] == ASCII_GLYPHS["hint"]
    assert glyphs_for("utf-8") == FANCY_GLYPHS


def test_colour_switch_off_and_on():
    report = lint_text("DELETE FROM app.sessions;", "q.sql")
    plain = render_text(report, color=False)
    coloured = render_text(report, color=True)
    assert "\x1b[" not in plain
    assert "\x1b[31m" in coloured
    assert ANSI.sub("", coloured) == plain


def test_rule_column_stays_aligned_when_colour_is_enabled():
    report = lint_text("SELECT * FROM app.users;\nSELECT * FROM app.other;", "q.sql")
    out = render_text(report, color=True, glyphs=FANCY_GLYPHS)
    rows = [ANSI.sub("", line) for line in out.splitlines() if "SL001" in line and "select-star" not in line]
    columns = {line.index("SL001") for line in rows}
    assert len(rows) == 2
    assert len(columns) == 1


def test_plan_text_render_lists_suggestions_and_hints():
    out = render_plan_text(_plan_analysis(), color=False, glyphs=FANCY_GLYPHS)
    assert out.startswith("sql-lens plan")
    assert "suggested indexes" in out
    assert "CREATE INDEX ON" in out
    assert "hint:" in out
    assert "result" in out and "PASS" in out


def test_complexity_text_render_has_signal_bars():
    report = score_text("SELECT a.x FROM t JOIN u ON t.id = u.id", path="q.sql")
    out = render_complexity_text(report, color=False, glyphs=FANCY_GLYPHS)
    assert out.startswith("sql-lens complexity")
    assert "joins" in out
    assert FANCY_GLYPHS["full"] in out
    assert FANCY_GLYPHS["times"] in out
    assert "worst grade" in out


# --------------------------------------------------------------------------- #
# GitHub Actions annotations
# --------------------------------------------------------------------------- #


def test_github_lint_annotations_carry_location_and_title():
    report = lint_text("SELECT * FROM app.users;\nDELETE FROM app.sessions;", "q.sql")
    lines = render_github_lint(report).strip().splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("::warning file=q.sql,line=1,col=8,title=SL001 select-star::")
    assert lines[1].startswith("::error file=q.sql,line=2,col=1,title=SL002 missing-where-dml::")
    assert "Hint: " in lines[1]


def test_github_lint_escapes_reserved_characters():
    finding = Finding(
        rule="SL099",
        title="demo",
        severity=Severity.INFO,
        message="100% bad\nnext line",
        line=3,
        col=2,
        path="a,b:c.sql",
        hint="50% off",
    )
    report = LintReport(findings=[finding], files=["a,b:c.sql"])
    out = render_github_lint(report)
    assert out.startswith("::notice file=a%2Cb%3Ac.sql,line=3,col=2,title=SL099 demo::")
    assert "100%25 bad%0Anext line" in out
    assert "50%25 off" in out
    assert "\n" not in out.rstrip("\n")


def test_github_lint_reports_parse_errors():
    out = render_github_lint(lint_text("SELECT FROM WHERE (", "broken.sql"))
    assert out.startswith("::error file=broken.sql,line=")
    assert "title=sql-lens parse error::" in out


def test_github_plan_annotations_point_at_the_plan_file():
    out = render_github_plan(_plan_analysis())
    lines = out.strip().splitlines()
    assert lines[0].startswith(
        "::warning file=examples/explain_orders.json,title=SLP001 sequential scan over many rows::"
    )
    assert "::notice file=examples/explain_orders.json,title=SLP005" in out


def test_plan_markdown_table():
    out = render_plan_markdown(_plan_analysis())
    assert out.startswith("| code | severity | plan finding | detail |")
    assert "| `SLP001` | warning |" in out


def test_plan_markdown_table_is_clean_when_nothing_found():
    analysis = analyse_plan(
        (ROOT / "examples" / "explain_orders.json").read_text(encoding="utf-8"),
        path="p.json",
        large_rows=10_000_000,
    )
    out = render_plan_markdown(analysis)
    assert "clean" in out


# --------------------------------------------------------------------------- #
# HTML report
# --------------------------------------------------------------------------- #


def test_html_exposes_filter_hooks_for_every_finding():
    report = lint_text("SELECT * FROM app.users;\nDELETE FROM app.sessions;", "q.sql")
    html = render_html(report)
    assert html.startswith("<!doctype html>")
    assert 'data-severity="warning"' in html and 'data-severity="error"' in html
    assert html.count('class="finding"') == 2
    assert 'class="chip active"' in html
    assert 'id="q"' in html
    assert 'class="rule-row" data-rule="SL001"' in html
    assert 'class="rule-row" data-rule="SL002"' in html
    assert 'id="clear"' in html


def test_html_clean_report_has_no_filter_toolbar():
    html = render_html(lint_text(CLEAN_SQL, "ok.sql"))
    assert "clean: no findings" in html
    assert 'id="q"' not in html
    assert 'class="rule-row"' not in html
    assert 'class="mix"' in html


def test_html_escapes_finding_text():
    finding = Finding(
        rule="SL001",
        title="x",
        severity=Severity.WARNING,
        message="<script>alert(1)</script>",
        line=1,
        col=1,
        path="<b>.sql",
        snippet="SELECT <img src=x onerror=alert(1)>",
        hint="</td></tr>",
    )
    html = render_html(LintReport(findings=[finding], files=["<b>.sql"]))
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<b>.sql" not in html
    assert "&lt;img src=x" in html
    assert "&lt;/td&gt;&lt;/tr&gt;" in html


def test_html_shows_parse_errors():
    html = render_html(lint_text("SELECT FROM WHERE (", "broken.sql"))
    assert "Parse errors" in html
    assert "could not be fully parsed" in html


def test_html_is_self_contained_and_deterministic():
    report = lint_text("SELECT * FROM app.users", "q.sql")
    html = render_html(report)
    assert html == render_html(report)
    assert "http://" not in html and "https://" not in html
    assert "<link" not in html and "src=" not in html
    assert "<iframe" not in html and "<svg" not in html


# --------------------------------------------------------------------------- #
# Version plumbing
# --------------------------------------------------------------------------- #


def test_package_version_matches_pyproject():
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"', text, re.M)
    assert match is not None
    assert match.group(1) == __version__


def test_json_reports_use_the_package_version():
    assert lint_text("SELECT 1;", "q.sql").to_dict()["version"] == __version__
    assert _plan_analysis().to_dict()["version"] == __version__
