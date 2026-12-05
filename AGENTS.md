# AGENTS.md

Instructions for coding agents working on `lifescience-academic-cli`.

## What this repo is

A zero-runtime-dependency Python CLI (`paper`) that gives agents one stable verb per
literature task: search, resolve, full text, citations, verify, export. It is **not**
an MCP server and should not grow one without an explicit request.

Read first:

- `README.md` — user-facing behavior
- `DESIGN.md` — output contract, command surface, source matrix, non-goals
- `docs/upstream-notes.md` — what was borrowed from the 8 upstream repos
- `SKILL.md` — the agent playbook, shipped as package data

## Hard constraints

1. Python ≥ 3.10, standard library only at runtime. `pypdf` stays an optional extra.
2. Default output is JSON on stdout; errors are JSON on stderr. Never print logs to stdout.
3. `ok` is the only success signal. Do not add commands that return bare arrays.
4. Keep exit codes stable: 1 internal, 2 validation, 3 not_found, 4 network,
   5 upstream, 6 rate_limit, 7 config, 8 unsupported.
5. Only legal OA routes. No Sci-Hub, no paywall bypass, no bulk crawling.
6. `vendor/upstream/` is read-only reference material; do not import or edit it.

## Layout

```
src/paper_cli/
  cli.py          argparse tree, schema introspection, main()
  commands.py     one handler per verb; returns exit code
  resolver.py     Identifier -> merged Paper
  models.py       Paper, Filters, merge_records, dedupe, sort
  http.py         request/retry/rate-limit/cache/DoH/download
  fulltext.py     JATS parsing, outline, section select/truncate, PDF text
  textutil.py     normalization, title similarity, HTML -> sections
  formats.py      BibTeX/RIS/CSL-JSON/NBIB
  sources/        one adapter per source + registry/presets
tests/            unit tests, no network by default
scripts/smoke.sh  end-to-end live smoke
```

## Commands

```bash
python3 -m pytest -q
PAPER_CLI_LIVE=1 python3 -m pytest -q tests/test_live.py
bash scripts/smoke.sh
python3 -m build            # if build is installed
pip install -e '.[pdf]'
```

Run from the repo root. Tests rely on `pythonpath = ["src"]` in `pyproject.toml`.

## Adding or changing a source

An adapter must expose the subset it supports:

- `search(query: str, filters: Filters, http: HttpClient, cfg: Config) -> SourceResult`
- `get(identifier: Identifier, http: HttpClient, cfg: Config) -> Paper | None`
- optionally `citations/references/similar/fulltext_xml`

Rules:

1. Use `http.get_json` / `http.request` / `http.download`; never call `urllib` directly.
2. Pass `source="<name>"` so rate limits, cache keys, and errors are attributed.
3. Return `Paper` with `ids` populated; do not put DOI/PMID at top level.
4. Parse defensively: missing fields are `None`/`""`, not exceptions.
5. Raise `PaperError` subclasses (`not_found`, `upstream`, `rate_limit`, `validation`),
   not bare exceptions.
6. Register the source in `sources/__init__.py` (`SOURCES`, capabilities, auth, rate).
7. Add a parser test with a captured fixture; no live network in unit tests.
8. Update the source matrix in `README.md` and `DESIGN.md`.

Conservative merge is intentional: strong IDs must match. Do not merge on title alone
when IDs conflict.

## Output changes

`data` shapes are a contract. Before changing one:

- Update every affected command handler and its tests.
- Update `README.md`, `DESIGN.md`, and `SKILL.md`.
- Keep `meta.next` executable and ≤ 4 entries.
- Keep partial success as `ok:true`; disclose failures in `meta.sources` /
  `meta.gaps` / `data.errors`.

## Full text and PDF

- Full text order: PMC efetch → Europe PMC JATS → arXiv HTML → PDF (optional pypdf).
- Always return `outline` and apply `--max-chars`; never dump a whole article by default.
- `paper pdf` resolves with `with_oa=True` so OpenAlex/Unpaywall PDF URLs are included;
  do not switch it back to the metadata-only fast path.
- Verify `%PDF-` magic before reporting a download; delete non-PDF files.
- EPMC `?pdf=render` often 403s; keep it as a last candidate.

## Network quirks (keep the workarounds)

- Fake-IP `198.18.0.0/15` breaks NCBI/EBI/CT.gov TLS. `PAPER_CLI_DOH=auto` resolves via
  AliDNS/Cloudflare DoH and patches only the target host. Do not remove this.
- Europe PMC can be slow; `http.py` caps it at 8s / 0 retries for hot paths.
- `paper health` must bypass cache and use bounded probes (≤15s, 0 retries); cached
  responses would make a down source look healthy.
- Crossref search must not send `select`; `reference-count` is invalid there.
- Europe PMC full text path is `/{PMCID}/fullTextXML`, **without** a `/PMC/` segment.
- OpenAlex `ids.pmcid` may lack the `PMC` prefix; normalize it.
- PubMed `MedlinePgn` abbreviations (`436-44`) must be expanded.

## Docs sync

`SKILL.md` exists twice:

- `SKILL.md` (repo root, readable by agents)
- `src/paper_cli/SKILL.md` (package data, used by `paper skill` after install)

Edit the root file, then copy it:

```bash
cp SKILL.md src/paper_cli/SKILL.md
```

`pyproject.toml` includes it via `[tool.setuptools.package-data]`.

## Style

- Type hints on public functions; `from __future__ import annotations`.
- Prefer small pure helpers in `textutil.py` / `models.py`; handlers orchestrate.
- No new dependency without a concrete, documented reason.
- Keep comments about *why* (upstream quirk, rate limit, fallback), not *what*.
- Do not reformat unrelated code in a focused change.
