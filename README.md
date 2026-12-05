# paper-search-cli

> An agent-native CLI for academic and biomedical literature.

一个给 **agent** 用的学术 / 生物医学文献 CLI。把「检索、取元数据、读全文、追引文、核验引用、导出」收敛成一套稳定的动词命令，默认输出机器可读 JSON，失败也返回可执行的下一步。

- 命令：`paper`（别名 `psearch`）
- Python ≥ 3.10，**零运行时依赖**
- 默认源：PubMed、Europe PMC、arXiv、OpenAlex、Crossref
- 只做合法开放获取（OA）：Unpaywall / OpenAlex / Europe PMC / PMC / arXiv，不做 Sci-Hub

---

## 为什么不是又一个 MCP

读完 8 个上游仓库后，结论是：agent 不缺「工具」，缺的是**一个动作一条命令、输出稳定、失败可恢复**的入口。`paper` 因此：

1. **一个动词一条命令**：`search` / `get` / `fulltext` / `citations` / `export`，不再暴露 46 个工具。
2. **默认 JSON envelope**：`{"ok":true,"data":...,"meta":...}`；错误写 stderr，带 `type/hint/retryable`。
3. **部分成功也是成功**：某个源挂了，结果照常返回，`meta.sources[]` 披露每个源的状态。
4. **省 token**：搜索摘要默认截断；全文先 `--outline` 再 `--section`；`--fields` 投影；`meta.next` 直接给下一条命令。
5. **零依赖**：纯标准库 `urllib` + `xml.etree` + `ThreadPoolExecutor`，降低 agent 环境安装失败率。
6. **可复现**：`meta.query`、`meta.sources`、`meta.fetched_at`、`meta.cache` 可回溯。

上游精读笔记（每个仓库可复用点与坑）在 [`docs/upstream-notes.md`](docs/upstream-notes.md)，完整设计在 [`DESIGN.md`](DESIGN.md)。

### 从上游吸收了什么

| 上游 | 吸收的能力 |
|---|---|
| `paper-search-mcp` | 统一 `Paper` 模型、源注册表与 `fast/fastest` 预设、OA 回退链（去掉 Sci-Hub）、arXiv 3 秒节流 |
| `mcp-simple-pubmed` | E-utilities 最小实现、PMC 全文路径与 PMID 校验 |
| `pubmed-mcp-server` | PubMed 完整过滤、iCite、MeSH、ID 互转的能力清单 |
| `pubmed-search-mcp` | 每源 `search_status`、部分失败披露；不做它的 46 工具/持久工作区 |
| `biomed-mcp` | typed 输出、ClinicalTrials v2 `fields` 投影、JATS→Markdown |
| `ScienceClaw` | arXiv LaTeX 全文「先目录、再取节」的省 token 思路 |
| `biomcp` | 顶层动词、`health` / `skill` / `cache`、`meta.next` 可执行提示 |
| `nature-academic-search` | 保守去重（冲突 ID 不合并）、`verify` 字段核验、导出格式 |
| `larksuite/cli` | `ok` envelope、stderr 错误、固定退出码、`schema` 自发现、`--dry-run` |

---

## 安装

```bash
git clone https://github.com/scalingx666-ai/paper-search-cli.git
cd paper-search-cli

python3 -m venv .venv
. .venv/bin/activate
pip install -e .
paper --version
```

也可以直接从 GitHub 安装：

```bash
pip install "paper-search-cli @ git+https://github.com/scalingx666-ai/paper-search-cli.git"
```

可选：需要从 PDF 抽全文时再装 `pypdf`（只有 `fulltext --via pdf` 用得到）：

```bash
pip install -e '.[pdf]'
```

也可以不安装，直接从源码跑：

```bash
PYTHONPATH=src python3 -m paper_cli --help
```

---

## 五分钟上手

```bash
# 1. 先看源通不通（并发、绕过缓存；单源最多 10s、0 重试）
paper health

# 2. 联邦检索：默认 5 源，去重后按相关度排序
paper search "CRISPR base editing" --source fast --limit 5

# 3. 任意 ID 取完整元数据（DOI/PMID/PMCID/arXiv/OpenAlex/S2/NCT）
paper get 10.1038/nature14539
paper get PMID:26017442 PMC8371605 arXiv:1706.03762

# 4. 先看全文目录，再按节取，避免一次灌 170 KB
paper fulltext PMC8371605 --outline
paper fulltext PMC8371605 --section methods --max-chars 8000

# 5. 追引文
paper citations PMID:26017442 --limit 10
paper references 10.1038/nature14539 --limit 20
paper similar 10.1038/nature14539 --limit 10

# 6. 核验一条引用（防止 agent 编造）
paper verify 10.1038/nature14539 \
  --title "Deep learning" --year 2015 --author "LeCun" --journal Nature

# 7. 导出
paper export PMID:26017442 --style bibtex
paper export PMID:26017442 10.1038/nature14539 --style ris --out refs.ris
```

### 常用场景

**只要最快的结果**

```bash
paper search "protein language model" --source fastest --limit 10
```

**生物医学预印本**

```bash
paper search "long COVID" --source biomed --year-from 2023 --limit 10
```

**下载 OA PDF**

```bash
paper pdf PMC8371605 --out ./papers/alphafold.pdf
paper pdf 10.1038/s41586-021-03819-2 --dry-run   # 只看候选 URL
```

**临床试验**

```bash
paper trial search "melanoma" --status RECRUITING --phase PHASE2 --limit 5
paper trial get NCT04280705
```

**MeSH 主题词**

```bash
paper mesh "diabetes mellitus" --limit 5
paper mesh --id D003920
```

**给 agent 的自发现**

```bash
paper schema              # 全命令树 + 输出/错误契约
paper schema search       # 单个命令的参数、类型、默认值
paper sources             # 每个源的能力、认证、限流
paper skill               # 打印 agent playbook
```

---

## 命令面

| 命令 | 作用 |
|---|---|
| `paper search <query>` | 多源检索、去重、排序；`--source all\|fast\|fastest\|biomed\|a,b` |
| `paper get <id...>` | 按 ID 取完整记录，可批量（≤20）；部分失败仍 `ok:true` |
| `paper fulltext <id>` | OA 全文；`--outline` 列目录，`--section` 取节，`--max-chars` 控预算 |
| `paper pdf <id>` | 下载合法 OA PDF；`--dry-run` 只列候选 |
| `paper citations <id>` | 谁引用了它 |
| `paper references <id>` | 它引用了谁 |
| `paper similar <id>` | 相关论文 |
| `paper metrics <id>` | iCite / OpenAlex 引用指标 |
| `paper verify <id>` | 核验标题/年份/作者/期刊/DOI/PMID |
| `paper export <id...>` | BibTeX / RIS / CSL-JSON / NBIB |
| `paper convert <id...>` | DOI/PMID/PMCID/arXiv/OpenAlex/S2 互转 |
| `paper mesh <term>` | MeSH 主题词查询 |
| `paper trial search\|get` | ClinicalTrials.gov v2 |
| `paper sources` | 源与能力矩阵 |
| `paper health` | 并发探测源连通性 |
| `paper schema [path]` | 机器可读的命令/参数说明 |
| `paper cache stats\|clear` | 本地缓存 |
| `paper config show\|init` | 配置（密钥掩码） |
| `paper skill` | 打印 `SKILL.md` |

### 全局 flag

| flag | 默认 | 说明 |
|---|---|---|
| `--format json\|md\|text\|ndjson` | `json` | 输出格式；`ndjson` 对数组逐行输出 |
| `--pretty` | off | JSON 缩进 2；默认紧凑单行 |
| `--fields a,b,c` | 全字段 | 只保留指定字段（记录列表） |
| `--no-cache` | off | 跳过读写缓存 |
| `--timeout SEC` | 20 | 单请求超时 |
| `--retries N` | 2 | 可重试错误的最大重试次数 |
| `--email ADDR` | env | NCBI/Unpaywall 联系邮箱 |
| `--quiet` | off | 不输出 stderr 进度 |
| `--verbose` | off | stderr 输出请求与重试日志 |

### search 过滤

```bash
paper search "Alzheimer" \
  --year-from 2023 --year-to 2026 \
  --type review --oa \
  --no-preprints --exclude-retracted \
  --author "De Strooper" --journal Nature \
  --min-citations 50 \
  --sort citations --limit 20
```

- `--sort relevance|citations|date`
- `--offset`：源支持分页时透传；不支持时多取后切片
- `--max-per-source N`：联邦检索每源配额
- `--full`：返回完整摘要/作者（默认紧凑）
- `--no-dedupe`：保留原始多源记录

### get 的批量与富化

```bash
paper get 10.1038/nature14539 PMID:26017442 --with oa,metrics
paper get - < ids.txt          # stdin，一行一个
paper get --ids-file ids.txt --id-type doi
```

`--with oa` 补 Unpaywall/OpenAlex 的 OA 位置；`--with metrics` 补 iCite。解析失败的 ID 进 `data.errors`，不会让整批失败。

---

## 输出契约

### 成功（stdout，exit 0）

```json
{
  "ok": true,
  "data": {
    "query": "CRISPR base editing",
    "results": [
      {
        "id": "pmid:26017442",
        "ids": {"pmid": "26017442", "doi": "10.1038/nature14539"},
        "title": "Deep learning",
        "authors": ["LeCun, Yann", "Bengio, Yoshua", "Hinton, Geoffrey"],
        "journal": "Nature",
        "year": 2015,
        "type": "review",
        "oa": false,
        "source": ["pubmed", "openalex"]
      }
    ]
  },
  "meta": {
    "command": "search",
    "count": 1,
    "sources": [
      {"name": "pubmed", "status": "ok", "returned": 5, "total": 1200, "elapsed_ms": 210}
    ],
    "dedupe": {"raw": 8, "merged": 3, "kept": 5},
    "next": ["paper get pmid:26017442", "paper fulltext pmid:26017442"],
    "fetched_at": "2026-12-05T18:00:00+08:00"
  }
}
```

- 列表型命令：记录在 `data.results`；单对象命令：`data` 就是记录。
- `meta.next` 最多 4 条，可直接复制执行。
- `meta.sources[].status`：`ok|empty|rate_limit|error|skipped`。
- 部分失败不会抛错；看 `meta.sources`、`meta.gaps`、`data.errors`。

### 失败（stderr，exit ≠ 0）

```json
{
  "ok": false,
  "error": {
    "type": "rate_limit",
    "subtype": "upstream_429",
    "code": 429,
    "message": "Europe PMC returned 429",
    "hint": "retry in 5s or set PAPER_CLI_EMAIL",
    "retryable": true,
    "retry_after_seconds": 5,
    "source": "europepmc"
  }
}
```

### 退出码

| type | exit | 场景 |
|---|---|---|
| `internal` | 1 | 未预期异常 |
| `validation` | 2 | 参数非法、ID 无法识别 |
| `not_found` | 3 | 所有源都解析不到、NCT 不存在 |
| `network` | 4 | DNS/TLS/连接超时 |
| `upstream` | 5 | 上游 5xx、响应格式异常 |
| `rate_limit` | 6 | 429 / 配额耗尽 |
| `config` | 7 | 缺 email/key、缓存目录不可写 |
| `unsupported` | 8 | 该源不支持此能力 |

**agent 判断成功只看 `ok`，不要看 exit code 或字符串。**

---

## 源与能力

| 源 | search | get | fulltext | citations | references | metrics | 认证 |
|---|---|---|---|---|---|---|---|
| `pubmed` | ✅ | ✅ PMID/DOI | ❌（转 PMC） | ❌ | ❌ | ✅ iCite | email 建议；key 提速 |
| `europepmc` | ✅ | ✅ | ✅ JATS | ✅ | ✅ | ✅ citedByCount | 无 |
| `arxiv` | ✅ | ✅ | ✅ HTML/PDF | ❌ | ❌ | ❌ | 无 |
| `openalex` | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | 可选 key |
| `crossref` | ✅ | ✅ DOI | ❌ | ❌ | ✅ | ✅ count | mailto 建议 |
| `semantic` | ✅ | ✅ | ❌ | ✅ | ✅ | ✅ | 可选 key；匿名易 429 |
| `biorxiv` / `medrxiv` | ✅* | ✅ DOI | ❌ | ❌ | ❌ | ❌ | 无 |
| `unpaywall` | ❌ | ✅ DOI→OA | ❌ | ❌ | ❌ | ❌ | **email 必填** |
| `icite` | ❌ | ❌ | ❌ | ❌ | ❌ | ✅ PMID | 无 |
| `clinicaltrials` | ✅ | ✅ NCT | ❌ | ❌ | ❌ | ❌ | 无 |
| `mesh` | ❌ | ✅ descriptor | ❌ | ❌ | ❌ | ❌ | 无 |

\* bioRxiv/medRxiv 没有检索 API：search 通过 Crossref `prefix:10.1101` + 客户端过滤实现，`meta.notes` 会标注 `best_effort`。

默认源集合：

- `all`：pubmed, europepmc, arxiv, openalex, crossref
- `fast`：openalex, crossref, pubmed
- `fastest`：openalex, crossref
- `biomed`：pubmed, europepmc, biorxiv, medrxiv

---

## 配置

优先级：CLI flag > 环境变量 > `~/.config/paper-cli/config.json` > 默认值。

```bash
paper config init            # 写模板；已存在则报错
paper config init --force    # 覆盖
paper config show            # 密钥掩码
```

| 环境变量 | 作用 |
|---|---|
| `PAPER_CLI_EMAIL` | NCBI/Unpaywall 联系邮箱（推荐） |
| `NCBI_API_KEY` | PubMed 10 req/s |
| `SEMANTIC_SCHOLAR_API_KEY` | Semantic Scholar 限流缓解 |
| `OPENALEX_API_KEY` | OpenAlex 礼貌池 |
| `UNPAYWALL_EMAIL` | Unpaywall 必填邮箱 |
| `PAPER_CLI_CACHE_DIR` | 缓存目录 |
| `PAPER_CLI_CACHE=off` | 全局关闭缓存 |
| `PAPER_CLI_TIMEOUT` | 单请求超时秒数 |
| `PAPER_CLI_RETRIES` | 重试次数 |
| `PAPER_CLI_DOH=auto\|on\|off` | DNS-over-HTTPS 策略 |
| `PAPER_CLI_SKILL` | 指定 `SKILL.md` 路径 |

缓存默认位置：macOS `~/Library/Caches/paper-cli`，Linux `~/.cache/paper-cli`。

---

## 网络：fake-IP 与 DoH

部分网络会把 NCBI / EBI / ClinicalTrials.gov 解析到 `198.18.0.0/15`（fake-IP），导致 TLS 握手 EOF。CLI 内置 `PAPER_CLI_DOH=auto`（默认）：

- 检测到 fake-IP 或连接/TLS 失败时，用 AliDNS（`223.5.5.5`）/ Cloudflare（`1.1.1.1`）的 DoH 解析真实 IP；
- 只替换目标 host 的 `getaddrinfo`，TLS SNI 仍是原域名；
- 解析结果进程内缓存 10 分钟；失败只影响该 host。

如果所在网络正常，可设 `PAPER_CLI_DOH=off` 省一次探测。

---

## 给 agent 的接入方式

1. 先跑 `paper health`，确认哪些源可用。
2. 读 `paper schema` 或 `paper skill`，不要猜参数。
3. 检索用 `--source fast` 起步；需要覆盖再 `all`。
4. 读全文永远先 `--outline`，再按 `--section` 取；不要一次拉全文。
5. 只信 `ok:true`；失败读 stderr 的 `error.hint`。
6. 引用前用 `paper verify` 核验；不要直接把搜索摘要当事实。

`SKILL.md` 是完整的 agent playbook，`paper skill` 会打印它。

---

## 开发

```bash
python3 -m pytest -q                 # 单元测试，不需要网络
PAPER_CLI_LIVE=1 python3 -m pytest -q tests/test_live.py   # 真实联网冒烟
bash scripts/smoke.sh                # 端到端 smoke
```

目录：

```
src/paper_cli/
  cli.py          argparse 树 + schema 自省
  commands.py     命令处理器
  resolver.py     ID → 合并记录
  models.py       Paper / 去重 / 合并 / 排序
  http.py         重试、限流、缓存、DoH
  fulltext.py     JATS → 分节
  textutil.py     文本归一化、HTML → 分节
  formats.py      BibTeX/RIS/CSL-JSON/NBIB
  sources/        每个源一个适配器
tests/            单元测试
vendor/upstream/  8 个上游 clone + lark-cli（本地只读参考，不提交；见 vendor/README.md）
```

### 非目标（v1）

- 不做 Sci-Hub、付费墙绕过、批量爬取。
- 不做本地 PDF 全文索引/向量检索。
- 不做 Zotero/EndNote 双向同步（只导出）。
- 不做持久研究工作区/证据账本。
- 不做 Web UI / MCP server（CLI 可被 agent 直接调用）。

---

## License

MIT。上游代码只作阅读参考，未复制进运行时。
