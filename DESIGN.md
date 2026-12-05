# lifescience-academic-cli 设计

> 一个给 agent 用的学术/生物医学文献 CLI：一条命令检索十几个源，任意 DOI/PMID/PMCID/arXiv ID
> 互转，读 OA 全文，走引文网络，核验引用，导出 BibTeX/RIS。默认 JSON，失败可机读，下一步可执行。

- 命令：`paper`
- 包：`lifescience-academic-cli`
- Python ≥ 3.10，**零运行时依赖**；`pypdf` 仅在 `fulltext --via pdf` 时需要（`pip install 'lifescience-academic-cli[pdf]'`）。
- 不做：绕过付费墙、Sci-Hub、批量爬取、PDF 全文索引、写入型操作。

---

## 1. 设计原则

1. **Agent 优先**：默认 JSON envelope；stdout 只放结果，stderr 放错误/进度；任何失败都有 `hint`。
2. **一个动作一条命令**：不为每个源暴露一个工具。源是 `--source`，能力是动词。
3. **默认省 token**：搜索摘要截断、`--fields` 投影、全文按节取、`meta.next` 直接给下一条命令。
4. **部分成功也是成功**：一个源挂了不拖垮整体；`meta.sources[]` 披露每个源的状态。
5. **保守合并**：强 ID 相同才合并；标题相似但 ID 冲突时不合并，避免把两篇论文揉成一篇。
6. **可复现**：`meta.query`、`meta.sources`、`meta.fetched_at`、`meta.cache` 都可回溯。
7. **零依赖**：标准库 `urllib` + `xml.etree` + `concurrent.futures`；降低 agent 环境安装失败率。

---

## 2. 命令面

```
paper search <query>            多源检索、去重、排序
paper get <id...>               按 ID 取完整元数据（可批量）
paper fulltext <id>             OA 全文，按节输出
paper pdf <id>                  下载 OA PDF
paper citations <id>            被引（谁引用了它）
paper references <id>           参考文献（它引用了谁）
paper similar <id>              相关论文
paper metrics <id>              引用指标（iCite / OpenAlex）
paper verify <id>               核验一条引用的字段
paper export <id...>            导出 BibTeX / RIS / CSL-JSON / NBIB
paper convert <id...>           DOI/PMID/PMCID/arXiv/OpenAlex ID 互转
paper mesh <term>               MeSH 主题词查询
paper trial search <query>      ClinicalTrials.gov 检索
paper trial get <NCT>           试验详情
paper sources                   源与能力矩阵
paper health                    源连通性探测
paper schema [command]          机器可读的命令/参数说明
paper cache stats|clear         本地缓存
paper config show|init          配置
paper skill                     打印 agent 工作流（SKILL.md）
paper --version
```

### 全局 flag

| flag | 默认 | 说明 |
|---|---|---|
| `--format json\|md\|text\|ndjson` | `json` | 输出格式；`ndjson` 对数组逐行输出 |
| `--pretty` | off | JSON 缩进 2；默认紧凑单行 |
| `--fields a,b,c` | 全字段 | 只保留指定字段（对记录列表生效） |
| `--no-cache` | off | 跳过读写缓存 |
| `--timeout SEC` | 20 | 单请求超时 |
| `--retries N` | 2 | 可重试错误的最大重试次数 |
| `--email ADDR` | env | NCBI/Unpaywall 联系邮箱 |
| `--quiet` | off | 不输出 stderr 进度 |
| `--verbose` | off | stderr 输出请求与重试日志 |

### search

```
paper search "CRISPR base editing" \
  --source fast \
  --limit 20 --sort citations \
  --year-from 2020 --year-to 2025 \
  --type review --oa \
  --no-preprints --exclude-retracted
```

- `--source`：`all`（默认）、`fast`、`fastest`、`biomed`，或逗号分隔的源名。
- `--sort`：`relevance`（默认）、`citations`、`date`。
- `--offset`：源支持分页时透传；不支持时多取后切片（`meta.offset_mode` 披露）。
- `--full`：返回完整摘要/作者，不做紧凑裁剪。
- `--max-per-source N`：联邦检索每源配额，默认不限制。
- `--min-citations N`：客户端过滤。
- `--exclude-retracted`：排除撤稿记录；默认不排除（PubMed/OpenAlex 有标记时披露 `retracted`）。

### get

```
paper get 10.1038/nature14539
paper get PMID:26017442 PMC8371605 arXiv:1706.03762
paper get --id-type doi 10.1038/nature14539
paper get - < ids.txt          # stdin，一行一个
paper get 10.1038/nature14539 --with oa,metrics
```

- 批量最多 20 个；最多 6 个 ID 并发解析，每个 ID 按类型走最优源（PMID/PMCID → PubMed+OpenAlex，DOI → OpenAlex+Crossref）。
- `--with oa,metrics`：`oa`（Unpaywall/OpenAlex OA 详情）、`metrics`（iCite/OpenAlex 引用指标）；可逗号分隔或重复传。
- 解析失败返回单条 `{id, error}`，整体仍 `ok:true`（部分失败）；全失败才 `ok:false`。

### fulltext

```
paper fulltext PMC8371605 --outline
paper fulltext PMC8371605 --section methods --max-chars 12000
paper fulltext 10.1038/s41586-021-03819-2 --section 2.1
paper fulltext arXiv:1706.03762 --section "3 Model Architecture"
```

- 路径：NCBI PMC efetch（有 PMCID）→ Europe PMC JATS → arXiv HTML → OA PDF（需 pypdf）。
- 输出 `sections[]`（`path/heading/text`）、`outline[]`（`path/heading/chars`）、`source`、`license`（类型，如 `cc-by`）、`truncated`。
- 默认 `--max-chars 20000`；`--outline` 只返回目录。
- 非 OA 时返回 `fulltext_unavailable`，`hint` 建议 `paper pdf` 或 `paper get`。

### pdf

```
paper pdf PMC8371605 --out ./papers/alphafold.pdf
paper pdf 10.1038/nature14539 --dry-run
```

- 候选：合并后的 `pdf_url`（OpenAlex `best_oa_location`）→ Unpaywall `oa_locations` → arXiv `/pdf/` → EPMC `?pdf=render`（常 403，最后尝试）。
- 限制 50 MB；校验 `%PDF-`；写临时文件后 `os.replace`；返回 `path/sha256/bytes/source/url`。
- `--dry-run` 只返回候选 URL，不下载。

### citations / references / similar

```
paper citations PMID:26017442 --limit 20 --sort citations
paper references 10.1038/nature14539 --limit 50
paper similar 10.1038/nature14539 --limit 10
```

- 默认 `--resolve`：把 ID 解析成标题/年份/DOI；`--no-resolve` 只返回 ID（快）。
- provider：`auto`（生物医学优先 Europe PMC，其余 OpenAlex）、`openalex`、`europepmc`、`crossref`、`semantic`。
- 输出边：`{relation, source, paper:{...}}`；`meta.gaps` 披露某方向不可用的源。

### metrics

```
paper metrics PMID:26017442
```

- iCite（RCR、NIH percentile、citation_count、cited_by_count）优先；无 PMID 用 OpenAlex。
- 返回 `{source, pmid, citation_count, relative_citation_ratio, nih_percentile, citations_by_year?}`。

### verify

```
paper verify 10.1038/nature14539 \
  --title "Deep learning" --year 2015 \
  --author "LeCun" --journal Nature
```

- 字段：`title/year/author/journal/doi/pmid`。
- 状态：`verified`（全部匹配）、`mismatch`（ID 解析成功但有字段不符）、`not_found`（ID 无法解析）、`manual_needed`（缺强 ID，无法自动核验）。
- 标题用 token Jaccard + `difflib` 双阈值；作者只比首位/通讯的姓；期刊做大小写/缩写归一。
- 输出 `fields[]`，每项 `{field, expected, actual, status}`。

### export

```
paper export PMID:26017442 10.1038/nature14539 --style bibtex
paper export --ids-file ids.txt --style ris --out refs.ris
```

- `--style bibtex|csl-json|ris|nbib`；默认 stdout，`--out` 原子写文件。
- 仅导出已解析记录；解析失败的 ID 写入 `meta.failed`，不生成假条目。

### convert

```
paper convert 10.1038/nature14539 PMID:26017442 arXiv:1706.03762
```

- 输出 `{input, ids:{doi,pmid,pmcid,arxiv,openalex,semantic}, source, status}`。
- 解析链：Europe PMC（DOI/PMID/PMCID）→ OpenAlex（DOI/PMID/PMCID/arXiv）→ arXiv（arXiv→DOI）→ Crossref（DOI）。
- 不做标题检索（歧义）。

### mesh

```
paper mesh "diabetes mellitus" --limit 5
paper mesh --id D003920
```

- NCBI `db=mesh` esearch + esummary；返回 `ui/name/tree_numbers/scope_note/entry_terms`。
- 附 `pubmed_query`：可直接粘进 `paper search` 的 `"<name>"[MeSH Terms]`。

### trial

```
paper trial search "melanoma" --status RECRUITING --limit 10
paper trial get NCT04280705
```

- ClinicalTrials.gov v2；`--cond/--intr/--status/--phase/--sponsor`。
- 输出 NCT、标题、状态、分期、条件、干预、申办方、入组数、关键日期、URL。
- `get` 额外给 eligibility、primary/secondary outcomes、locations。

### sources / health / schema

- `paper sources`：每源 `name/capabilities/auth/rate_limit/coverage`。
- `paper health`：并发探测每源，**绕过缓存**，单源最多 15s、0 重试；输出 `ok/degraded/down/skipped`、`latency_ms`、`detail`。
- `paper schema [path]`：从 argparse 树生成 JSON，包含 `name/description/args[]/subcommands[]`；`paper schema` 返回全树 + 输出/错误契约。

---

## 3. 统一 Paper 模型

```json
{
  "id": "pmid:26017442",
  "ids": {"pmid": "26017442", "doi": "10.1038/nature14539", "pmcid": "PMC8371605",
          "arxiv": "1706.03762", "openalex": "W2919115771", "semantic": "..."},
  "title": "Deep learning",
  "authors": ["Yann LeCun", "Yoshua Bengio", "Geoffrey Hinton"],
  "abstract": "...",
  "journal": "Nature",
  "year": 2015,
  "date": "2015-05-27",
  "type": "review",
  "volume": "521", "issue": "7553", "pages": "436-444",
  "url": "https://doi.org/10.1038/nature14539",
  "pdf_url": "",
  "oa": true, "oa_status": "green", "license": "cc-by",
  "citations": 113064,
  "references_count": 84,
  "retracted": false,
  "source": ["pubmed", "openalex", "europepmc"],
  "score": 0.92,
  "extra": {"mesh": ["..."]}
}
```

- `id` 规范优先级：`pmid > doi > pmcid > arxiv > openalex > semantic > nct > title:<hash>`。
- `ids` 只放非空值；顶层不重复放 `doi/pmid/...`，agent 统一读 `ids`。
- 搜索默认紧凑：`abstract` ≤ 800 字符、作者 ≤ 6 位（多出 `et al.`）、`extra` 省略；`--full` 或 `get` 给完整值。
- `source` 是**提供过该记录任一字段**的源集合，不是最后一次覆盖的源。

---

## 4. 输出契约

### 成功（stdout，exit 0）

```json
{"ok": true, "data": {"query": "...", "results": [...]},
 "meta": {"command": "search", "count": 10, "total": 1234, "cached": false,
          "sources": [{"name": "pubmed", "status": "ok", "returned": 10, "total": 1234, "elapsed_ms": 210}],
          "next": ["paper get PMID:26017442", "paper fulltext PMID:26017442"]}}
```

- 列表型命令：`data` 是对象，记录放 `data.results`；单对象命令：`data` 就是记录。
- `meta.next` 最多 4 条，必须是可直接复制执行的命令。
- `meta.sources[].status`：`ok|empty|rate_limit|error|skipped`。

### 失败（stderr，exit ≠ 0）

```json
{"ok": false,
 "error": {"type": "rate_limit", "subtype": "upstream_429", "code": 429,
           "message": "Europe PMC returned 429", "hint": "retry in 5s or set PAPER_CLI_EMAIL",
           "retryable": true, "retry_after_seconds": 5, "source": "europepmc"}}
```

### 错误类别与退出码

| type | exit | 场景 |
|---|---|---|
| `validation` | 2 | 参数非法、ID 无法识别、互斥 flag |
| `not_found` | 3 | ID 在所有源都解析不到、NCT 不存在 |
| `network` | 4 | DNS/TLS/连接超时 |
| `upstream` | 5 | 上游 5xx、响应格式异常 |
| `rate_limit` | 6 | 429 / 配额耗尽 |
| `config` | 7 | 缺 email/key、缓存目录不可写 |
| `unsupported` | 8 | 该源不支持此能力（如 PubMed 无 PDF） |
| `internal` | 1 | 未预期异常 |

- 部分失败（search 至少一个源成功、get 至少一个 ID 成功）→ `ok:true`，失败明细在 `meta.sources` / `data.errors`。
- 全失败才抛错误 envelope。

---

## 5. 源与能力矩阵

| 源 | search | get | fulltext | citations | references | metrics | 认证 | 限流 |
|---|---|---|---|---|---|---|---|---|
| `pubmed` | ✅ | ✅ PMID/DOI | ❌（转 PMC） | ❌ | ❌ | ✅ iCite* | email 建议 | 3/s（key 10/s） |
| `europepmc` | ✅ | ✅ | ✅ JATS | ✅ | ✅ | ✅ citedByCount | 无 | ~5/s |
| `arxiv` | ✅ | ✅ | ✅ HTML/PDF | ❌ | ❌ | ❌ | 无 | 1/3s |
| `openalex` | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | 可选 key | ~10/s |
| `crossref` | ✅ | ✅ DOI | ❌ | ❌ | ✅ | ✅ count | mailto 建议 | ~5/s |
| `semantic` | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | 可选 key | 无 key 易 429 |
| `biorxiv` | ✅* | ✅ DOI | ❌ | ❌ | ❌ | ❌ | 无 | ~2/s |
| `medrxiv` | ✅* | ✅ DOI | ❌ | ❌ | ❌ | ❌ | 无 | ~2/s |
| `unpaywall` | ❌ | ✅ DOI→OA | ❌ | ❌ | ❌ | ❌ | **email 必填** | ~5/s |
| `clinicaltrials` | ✅ | ✅ NCT | ❌ | ❌ | ❌ | ❌ | 无 | ~5/s |
| `icite` | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ PMID | 无 | ~5/s |
| `mesh` | ❌ | ✅ descriptor | ❌ | ❌ | ❌ | ❌ | 无 | 3/s |

\* `paper metrics` 对 PMID 走 iCite；PubMed 本身不提供引文边。bioRxiv/medRxiv 没有检索 API：search 通过 Crossref `prefix:10.1101` + 客户端过滤实现，`meta` 标注 `best_effort`。

默认源集合：

- `all`：pubmed, europepmc, arxiv, openalex, crossref（5 个，覆盖生物医学 + 通用 + 预印本）。
- `fast`：openalex, crossref, pubmed（3 个，低延迟）。
- `fastest`：openalex, crossref（2 个）。
- `biomed`：pubmed, europepmc, biorxiv, medrxiv。

### 各源实现要点

- **PubMed**：`esearch` → `efetch(retmode=xml)`；`retstart` 分页；`sort=relevance|pub_date`；日期用 `mindate/maxdate/datetype=pdat`；类型/OA/预印本/撤稿拼进 `term`；`--sort citations` 时批量 iCite 补齐引用数。
- **Europe PMC**：`resultType=core`；`cursorMark` 只用于全量；`--offset` 用“多取后切片”；全文用 `/{pmcid}/fullTextXML`（**不带 source 段**，实测 `PMC/PMCxxx` 会 404）。
- **arXiv**：`all:` 前缀；Atom 解析；3 秒节流；`Rate exceeded.` 视为可重试。
- **OpenAlex**：`select` 投影；摘要从 `abstract_inverted_index` 还原；引用 `filter=cites:W...`；参考文献 `filter=openalex:W1|W2` 批量取。
- **Crossref**：`query.bibliographic`；`select` 不支持所有字段，故不投影；摘要常缺失。
- **Semantic Scholar**：`fields` 显式列；无 key 时 429 是常态，标记 `rate_limit` 并继续。
- **bioRxiv/medRxiv**：details API 按 DOI 取；search 走 Crossref 前缀。
- **Unpaywall**：`email` 必填；只读 `best_oa_location/oa_status`。
- **iCite**：`pmids` 批量 ≤100；只取需要的 `fl` 字段。
- **ClinicalTrials**：`fields` 只取 summary 模块；`pageToken` 分页。

---

## 6. 缓存、限流、网络

### 缓存

- 目录：`PAPER_CLI_CACHE_DIR` 或平台默认（macOS `~/Library/Caches/paper-cli`，Linux `~/.cache/paper-cli`）。
- 键：`sha256(method + url + 排序后的 query + Accept)`；文件 `ab/cd/<hash>.json`。
- 值：`{v, url, fetched_at, status, content_type, body}`；只缓存 2xx 文本，≤5 MB。
- TTL：search 10 min；metadata 24 h；fulltext 7 d；citations/references 6 h；health 60 s。
- 写入：临时文件 + `os.replace`；读损坏文件视为 miss。
- `--no-cache` 完全绕过；`PAPER_CLI_CACHE=off` 全局关闭。

### 限流

每 host 令牌桶，进程内共享；`429` 读取 `Retry-After`，无则指数退避（1s, 2s, 4s + jitter），最多 `--retries` 次。
跨进程不协调（agent 并发调用时由缓存和退避兜底）。

| host | 速率 |
|---|---|
| eutils.ncbi.nlm.nih.gov | 3/s（key 10/s） |
| www.ebi.ac.uk | 5/s |
| export.arxiv.org | 1/3s |
| api.openalex.org | 10/s |
| api.crossref.org | 5/s |
| api.semanticscholar.org | 1/s（无 key） |
| api.biorxiv.org | 2/s |
| api.unpaywall.org | 5/s |
| icite.od.nih.gov | 5/s |
| clinicaltrials.gov | 5/s |

### DNS / 网络

部分网络会把被墙域名解析到 `198.18.0.0/15`（fake-IP），导致 TLS 握手 EOF。CLI 内置：

- `PAPER_CLI_DOH=auto`（默认）：系统解析落在 `198.18.0.0/15` 或连接/TLS 失败时，用 DoH（AliDNS `223.5.5.5`，备用 Cloudflare `1.1.1.1`）解析真实 IP，仅对目标 host 替换 `socket.getaddrinfo`，TLS SNI 仍用原域名。
- `on`：总是 DoH；`off`：只用系统 DNS。
- 解析结果进程内缓存 10 分钟；失败只影响该 host，不让整个命令崩。

---

## 7. 安全与边界

- 只读：不写远端、不发消息、不改配置（`config init` 除外，且只写本地）。
- 下载：只允许 http/https，最多 50 MB，拒绝 `file://`、内网 IP、重定向到非 http(s)；PDF 校验 magic。
- 输出：终端文本做 ANSI/控制字符清洗；不把上游 HTML 原样打印。
- 密钥：只从 env/本地配置读；`config show` 掩码；错误信息不包含 query 中的 `api_key/email`。
- 不做 Sci-Hub；不声称覆盖 CNKI/万方/Web of Science/Scopus/Embase。
- 医学内容：输出是文献元数据/摘要，不是医疗建议；`paper trial` 结果附 registry URL。

---

## 8. 非目标（v1）

- 不做本地 PDF 全文索引/向量检索。
- 不做 Zotero/EndNote 双向同步（只导出）。
- 不做持久研究工作区/证据账本（`pubmed-search-mcp` 的 46 工具形态）。
- 不做写操作（笔记、收藏、订阅）。
- 不做 Web UI/MCP server（CLI 可被 agent 直接调用；MCP 包装留给后续）。
