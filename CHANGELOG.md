# Changelog

All notable changes to sql-lens are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [1.1.0] - 2026-12-23

### Added

- **`--format github`** for `lint` and `plan`: GitHub Actions workflow commands
  pointing at the finding's file, line and column, with severities mapped to
  error / warning / notice and a `title` of the rule code plus rule name. `%`,
  CR/LF and (inside properties) `,` and `:` are escaped per the workflow
  command rules. `plan` also gains `--format markdown`.
- **Interactive HTML report**: one self-contained file with summary cards, a
  severity mix bar, a per-rule bar list that filters the table on click,
  severity filter chips, a live search box (`/` to focus, `Esc` to clear) and a
  light/dark toggle remembered in `localStorage`. Inline CSS and JavaScript
  only, no network request, byte-identical output for identical input.
- **Terminal report redesign**: header and verdict rule lines, per-file finding
  tallies (`4W 2I`), source snippets with their line number in a gutter, `hint:`
  lines behind a `↳` arrow, a by-rule table with a proportional share bar, and
  per-signal bars in `complexity`.
- **Encoding-aware glyphs**: `glyphs_for()` picks glyphs per output encoding, so
  a GBK or cp1252 pipe degrades to ASCII (`-> hint:`, `[ok]`, `#`/`.` bars)
  instead of raising `UnicodeEncodeError`.
- `rules` and `dialects` render with colour, aligned columns and `--no-color`.

### Changed

- Columns are padded before ANSI colour is painted, so the location, severity
  and rule columns stay aligned in coloured terminal output.
- `--version` and the JSON reports read the version from `sql_lens._version`;
  the package version is now 1.1.0.
- Tests: 198 to 228 (renderer layout, HTML hooks, annotation escaping, glyph
  fallback, version drift).

## [1.0.0] - 2026-11-23

First public release.

### Added

- **Tokenizer** built on one master regular expression per dialect, recording
  line, column, quoting style and newline-before for every token. Supports
  comments (nested block comments in PostgreSQL), string literals with doubled
  quotes, PostgreSQL dollar-quoting, and placeholders (`$1`, `?`, `:name`, `%s`).
- **Recursive-descent parser** for SELECT / INSERT / UPDATE / DELETE with CTEs
  (including `RECURSIVE`), joins, derived tables, subqueries, set operations,
  window functions, `CASE`, casts and dialect-specific limit syntaxes. DDL and
  other statements are preserved as raw token streams.
- **20 lint rules** (`SL001`-`SL020`) with fixed severities, per-rule messages,
  source snippets, fix hints and per-rule reporting. Findings are sorted by
  position and are byte-for-byte deterministic.
- **Plan analyzer** for `EXPLAIN (ANALYZE, FORMAT JSON)`: five diagnosis codes
  (`SLP001`-`SLP005`) and up to three `CREATE INDEX` suggestions ranked by the
  number of rows each filter discarded.
- **Deterministic formatter** with a fixed style and a token-signature guard that
  refuses to return output whose token stream differs from the input.
- **Complexity scorer** with weights for joins, subquery depth, CTEs, predicates,
  selected columns, aggregates, set operations, window functions and CASE
  branches, mapping to an A-F grade.
- **CLI** with six commands (`lint`, `plan`, `format`, `complexity`, `rules`,
  `dialects`), four report formats (text, JSON, HTML, Markdown), documented exit
  codes 0/1/2, and `--stdin` support.
- **Bundled examples**: a report query with four real lint problems, an
  `UPDATE` without `WHERE`, a correlated N+1 subquery, a formatter reference
  file, a migration file, and a real PostgreSQL plan captured by
  `benchmarks/make_plan_fixture.py`.
- **Benchmarks** (`python benchmarks/run.py`) that generate `results.json` and
  `RESULTS.md` from a deterministic workload at 100 KB, 500 KB and 1 MB.

### Known limitations

- No `--fix` yet; every finding is report-only.
- Schema-free: nullability and index rules report patterns, not certainties.
- Lint throughput is about 0.7 MB/s; the roadmap targets 5 MB in under 3 s.
