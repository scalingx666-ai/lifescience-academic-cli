---
name: paper-search
description: Agent playbook for the `paper` CLI — search PubMed/Europe PMC/arXiv/OpenAlex/Crossref, resolve IDs, read open-access full text by section, follow citations, verify references, and export BibTeX/RIS. Use when a task needs literature search, paper metadata, full text, citation checks, or bibliography export.
---

# paper — agent playbook

`paper` is a read-only literature CLI. One verb per intent. JSON by default.
Use it instead of scraping PubMed/arXiv pages or calling per-source MCP tools.

**Success is `ok:true`. Never parse exit code alone, never scrape stderr prose for data.**

## 0. Before you search

```bash
paper health
```

- `status: ok` → usable. `degraded` → rate-limited, still try. `down` → skip that source.
- If all sources are down, check `PAPER_CLI_DOH` / network before retrying.

Discover exact flags instead of guessing:

```bash
paper schema                 # whole command tree + contract
paper schema search          # args, types, defaults, choices
paper sources                # capabilities, auth, rate limits
```

## 1. Pick the smallest command

| Intent | Command |
|---|---|
| Find papers by topic | `paper search "<query>" --source fast --limit 10` |
| Get metadata for a known ID | `paper get <id> [<id>...]` |
| Convert IDs | `paper convert <id>...` |
| Read OA full text | `paper fulltext <id> --outline` → `--section <path>` |
| Download OA PDF | `paper pdf <id> --out` |
| Who cites it | `paper citations <id> --limit 20` |
| What it cites | `paper references <id> --limit 20` |
| Related work | `paper similar <id> --limit 10` |
| Citation metrics | `paper metrics <id>` |
| Check a citation | `paper verify <id> --title ... --year ...` |
| Bibliography | `paper export <id>... --style bibtex` |
| Clinical trial | `paper trial search "<query>"` / `paper trial get NCT...` |
| MeSH term | `paper mesh "<term>"` |

Do **not** use `search` to resolve a known DOI/PMID — `get` is cheaper and exact.
Do **not** use `get` for topic discovery — it needs an ID.

## 2. IDs

Accepted forms (auto-detected):

- DOI: `10.1038/nature14539`, `https://doi.org/...`
- PMID: `26017442`, `PMID:26017442`
- PMCID: `PMC8371605`
- arXiv: `1706.03762`, `arXiv:1706.03762`
- OpenAlex: `W2919115771`
- Semantic Scholar: `S2:...` / 40-char hex
- NCT: `NCT04280705`

Force a type only when ambiguous: `--id-type doi`.

Batch limit: **20 IDs per call**. Split larger sets.

## 3. Search: start fast, widen only if needed

```bash
paper search "CRISPR base editing" --source fast --limit 5
paper search "Alzheimer" --source all --year-from 2023 --type review --oa --limit 20
paper search "long COVID" --source biomed --sort date --limit 10
```

Source presets:

- `fastest`: OpenAlex + Crossref. Lowest latency, no PubMed-specific filters.
- `fast`: OpenAlex + Crossref + PubMed. Default for most tasks.
- `all`: PubMed + Europe PMC + arXiv + OpenAlex + Crossref. Best recall, slower.
- `biomed`: PubMed + Europe PMC + bioRxiv + medRxiv. Biomedical/preprint focus.

Rules:

- Read `data.results`; use `ids` (not top-level fields) for follow-up commands.
- Check `meta.sources[]` for per-source status; `meta.notes[]` for `best_effort`.
- If zero results, retry once with `--source all` and a broader query before concluding.
- `--full` only when you need full abstracts/authors; default is compact.

Every result gives `meta.next` — executable follow-ups. Prefer them over constructing commands.

## 4. Full text: never pull it all at once

Always:

```bash
paper fulltext PMC8371605 --outline
```

Then select:

```bash
paper fulltext PMC8371605 --section methods --max-chars 8000
paper fulltext PMC8371605 --section 3.1 --max-chars 6000
paper fulltext arXiv:1706.03762 --section "Model Architecture"
```

- `--section` accepts a path (`3`, `3.1`) or heading substring.
- Selecting `3` includes its subsections.
- `--max-chars 0` = unlimited (avoid unless the user explicitly wants everything).
- `outline[].chars` tells you the cost before fetching.
- `source` tells you the route: `pmc`, `europepmc`, `arxiv`, `pdf:*`.
- If `fulltext` returns `not_found`, do not keep retrying; try `paper pdf` or fall back to abstract via `paper get`.

**PDF fallback** needs the optional extra:

```bash
pip install 'lifescience-academic-cli[pdf]'
```

## 5. Citations and references

```bash
paper citations PMID:26017442 --limit 20
paper references 10.1038/nature14539 --limit 20
paper similar 10.1038/nature14539 --limit 10
```

- `--provider auto` picks Europe PMC for PMIDs, OpenAlex otherwise; it falls back automatically.
- `meta.gaps[]` lists providers that failed. Results are still valid.
- `--no-resolve` returns IDs only and is cheaper when you just need counts/edges.
- For citation counts only, `paper metrics <id>` is cheaper than paging citations.

## 6. Verify before citing

Use this whenever you are about to put a citation in a deliverable, especially if the
reference came from model memory:

```bash
paper verify 10.1038/nature14539 \
  --title "Deep learning" --year 2015 \
  --author "LeCun" --journal Nature
```

Statuses:

- `verified`: all supplied fields match.
- `mismatch`: ID resolved but a field differs — inspect `fields[]` before citing.
- `not_found`: ID could not be resolved — do not cite.
- `manual_needed`: no strong ID; search first.

`mismatch` is not automatically wrong (titles can differ by punctuation), but check
`fields[].expected` vs `actual` and prefer the source record.

## 7. Export

```bash
paper export PMID:26017442 --style bibtex
paper export PMID:26017442 10.1038/nature14539 --style ris --out refs.ris
paper export --ids-file ids.txt --style csl-json --out refs.json
```

Styles: `bibtex`, `ris`, `csl-json`, `nbib`.
- `--out` writes atomically; otherwise content is in `data.content`.
- Failed IDs are in `data.failed`; do not invent entries for them.

## 8. Output contract

Success (stdout, exit 0):

```json
{"ok": true, "data": {...}, "meta": {"command": "search", "count": 5,
 "sources": [{"name": "pubmed", "status": "ok", "returned": 5}],
 "next": ["paper get pmid:...", "paper fulltext pmid:..."],
 "fetched_at": "..."}}
```

Error (stderr, exit ≠ 0):

```json
{"ok": false, "error": {"type": "rate_limit", "message": "...",
 "hint": "retry in 5s", "retryable": true, "source": "europepmc"}}
```

Exit codes: 2 validation, 3 not_found, 4 network, 5 upstream, 6 rate_limit,
7 config, 8 unsupported, 1 internal.

Partial success is normal: `ok:true` plus `meta.sources[].status` / `meta.gaps[]` /
`data.errors[]`. Do not treat a single failed source as total failure.

## 9. Error recovery

| Symptom | Action |
|---|---|
| `validation` / exit 2 | Fix args; run `paper schema <cmd>` |
| `not_found` / exit 3 | Try `paper convert <id>`; then `paper search "<title>"` |
| `network` / exit 4 | Run `paper health`; check VPN/proxy; retry once |
| `upstream` / exit 5 | Retry with `--source fast` or a different provider |
| `rate_limit` / exit 6 | Wait `retry_after_seconds`, set `PAPER_CLI_EMAIL`/keys, or use `--source fastest` |
| `unsupported` / exit 8 | That source lacks the capability; switch provider or command |
| Empty `fulltext` | Try `--via pmc`, `--via arxiv`, `--via pdf`; else `paper pdf` |
| PDF 403/HTML | Candidate is not a real PDF; use `--dry-run` to inspect, try another ID form |

Retry only once for transient errors. Do not loop on `not_found`.

## 10. Token discipline

- Search: default compact; `--fields id,title,year,ids` for scanning.
- Full text: `--outline` first; then one section with `--max-chars`.
- Citations: `--no-resolve` when you only need IDs; `--limit` small.
- Use `--format ndjson` for streaming large lists; `--format md` only for humans.
- Never print an entire JATS XML or PDF; the CLI already sections/truncates.

## 11. Anti-patterns

- ❌ Calling `paper search` with a DOI/PMID as the query.
- ❌ Pulling full text without `--outline` or `--max-chars`.
- ❌ Assuming `meta.sources` all succeeded.
- ❌ Citing a paper because it appeared in search results without `get`/`verify`.
- ❌ Using `--source all` for every query (slow, rate-limit risk).
- ❌ Parsing `meta.next` as data; it is only a command suggestion.
- ❌ Retrying `not_found` in a loop.

## 12. Environment

- `PAPER_CLI_EMAIL`: polite pool for NCBI/Unpaywall (recommended).
- `NCBI_API_KEY`: PubMed 10 req/s.
- `SEMANTIC_SCHOLAR_API_KEY`: reduces S2 429s.
- `OPENALEX_API_KEY`: OpenAlex polite pool.
- `UNPAYWALL_EMAIL`: required for Unpaywall OA lookup.
- `PAPER_CLI_CACHE=off`, `PAPER_CLI_TIMEOUT`, `PAPER_CLI_RETRIES`.
- `PAPER_CLI_DOH=auto|on|off`: fake-IP/TLS workaround; default `auto`.

Config: `~/.config/paper-cli/config.json` (`paper config show` masks secrets).

## 13. Minimal recipes

**Topic → 3 papers → read one**

```bash
paper search "protein language model" --source fast --limit 3
paper get <best-id> --with oa
paper fulltext <best-id> --outline
paper fulltext <best-id> --section introduction --max-chars 4000
```

**Check a suspicious reference**

```bash
paper verify 10.xxxx/yyyy --title "<title>" --year <year> --author "<first author>"
```

**Build a BibTeX file**

```bash
paper export PMID:1 PMID:2 PMID:3 --style bibtex --out refs.bib
```

**Clinical landscape**

```bash
paper trial search "melanoma" --status RECRUITING --phase PHASE2 --limit 10
paper trial get NCT04280705
```
