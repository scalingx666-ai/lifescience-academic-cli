# lifescience-academic-cli

> An agent-native CLI for life science and academic literature.

一个给 **agent** 用的生命科学 / 学术文献 CLI。把「检索、取元数据、读全文、追引文、核验引用、导出」收敛成一套稳定的动词命令，默认输出机器可读 JSON，失败也返回可执行的下一步。

> 改名说明：仓库与发行包为 `lifescience-academic-cli`；可执行命令仍是 `paper` / `psearch`，配置与缓存命名空间仍是 `paper-cli`，已有用法不需要改。

- 发行包：`lifescience-academic-cli`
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
git clone https://github.com/scalingx666-ai/lifescience-academic-cli.git
cd lifescience-academic-cli

python3 -m venv .venv
. .venv/bin/activate
pip install -e .
paper --version
```

也可以直接从 GitHub 安装：

```bash
pip install "lifescience-academic-cli @ git+https://github.com/scalingx666-ai/lifescience-academic-cli.git"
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
# 1. 先看源通不通（并发、绕过缓存；单源最多 15s、0 重试）
paper health

# 2. 联邦检索：默认 5 源，去重后按相关度排序
paper search "CRISPR base editing" --source fast --limit 5

# 3. 任意 ID 取完整元数据（DOI/PMID/PMCID/arXiv/OpenAlex/S2/NCT）
paper get 10.1038/nature14539
paper get PMID:26017442 PMC8371605 arXiv:1706.03762

# 4. 先看全文目录，再按节取，避免一次灌 170 KB
paper fulltext PMC8371605 --outline
paper fulltext PMC8371605 --section "Evoformer" --max-chars 8000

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

## 实测示例与输出

> 这一节不是伪代码，而是 **2026-12-05 在 macOS + Python 3.14.7 上逐条真实运行** 的结果。命令都通过 `PYTHONPATH=src python3 -m paper_cli` 执行，走真实网络；长 JSON 用 `…` 截断，路径统一写成 `~/...` 或 `/tmp/...`。检索结果和引用数会随时间变化，下面的值是这次快照。

### 覆盖表

| 命令 | 实测 | 结果 |
|---|---|---|
| `paper --version` | exit 0 | `paper 0.1.0` |
| `paper health` | exit 0 | 10 ok / 1 degraded / 0 down / 1 skipped |
| `search --source fastest` | exit 0 | 3 条，2 个源 |
| `search --source fast` | exit 0 | 3 条，3 个源 |
| `search --source all` | exit 0 | 2 条，5 个源 |
| `search --source biomed` | exit 0 | 2 条；Europe PMC 单源报错但整体 `ok:true` |
| `search --fields` / `--format md` / `--format ndjson` | exit 0 | 投影与三种渲染均正常 |
| `get` 单条 DOI / PMID | exit 0 | ID 合并、OA、引用数正常 |
| `get` 批量 / `--ids-file` / `get -` | exit 0 | 2 条记录，0 错误 |
| `fulltext --outline`（PMC / arXiv） | exit 0 | 20 / 28 个 section |
| `fulltext --section` | exit 0 | 按节返回，`truncated` 生效 |
| `pdf --dry-run` / `pdf` | exit 0 | 候选 URL / 实际 PDF 2,215,244 bytes |
| `citations` / `references` / `similar` | exit 0 | OpenAlex 与自动 provider 均可用 |
| `metrics` / `verify` | exit 0 | iCite 指标 / 字段核验 `verified` |
| `export` BibTeX/RIS/CSL-JSON/NBIB、`--out` | exit 0 | 内容与文件写出均正常 |
| `convert` | exit 0 | DOI/PMID/arXiv 互转 |
| `mesh` 关键词 / `--id` | exit 0 | 主题词与 descriptor UI 查询 |
| `trial search` / `trial get` | exit 0 | 临床试验检索与详情 |
| `sources` / `schema` / `cache` / `config` / `skill` | exit 0 | 自发现与本地状态 |
| 错误路径 | exit 2 / 3 / 5 | 参数、未找到、上游错误按契约返回 |

### 1. 版本与健康检查

```bash
$ paper --version
paper 0.1.0
```

`--version` 直接输出纯文本，不走 JSON envelope；给脚本判断版本时直接读这一行。

```bash
$ paper health
```

一次真实快照（为了可读性，逐行展开）：

```json
{
  "ok": true,
  "data": {
    "results": [
      {"name": "pubmed", "status": "ok", "latency_ms": 1054},
      {"name": "europepmc", "status": "ok", "latency_ms": 4534},
      {"name": "arxiv", "status": "ok", "latency_ms": 655},
      {"name": "openalex", "status": "ok", "latency_ms": 1043},
      {"name": "crossref", "status": "ok", "latency_ms": 1983},
      {"name": "semantic", "status": "degraded", "latency_ms": 1175,
       "detail": "Upstream returned 429 for https://api.semanticscholar.org/graph/v1/paper/search?query=CRISPR&limit=1&fields=title"},
      {"name": "biorxiv", "status": "ok", "latency_ms": 2441},
      {"name": "medrxiv", "status": "ok", "latency_ms": 1305},
      {"name": "unpaywall", "status": "skipped", "latency_ms": 0,
       "detail": "set PAPER_CLI_EMAIL to test"},
      {"name": "icite", "status": "ok", "latency_ms": 2588},
      {"name": "clinicaltrials", "status": "ok", "latency_ms": 899},
      {"name": "mesh", "status": "ok", "latency_ms": 692}
    ]
  },
  "meta": {
    "command": "health",
    "ok": 10,
    "degraded": 1,
    "down": 0,
    "skipped": 1,
    "fetched_at": "2026-12-05T19:24:22+08:00"
  }
}
```

读法：

- `semantic` 的 429 是匿名访问 Semantic Scholar 的常见状态，配 `SEMANTIC_SCHOLAR_API_KEY` 可缓解，不影响其它源。
- `unpaywall` 显示 `skipped`，因为没设 `PAPER_CLI_EMAIL`；它不是故障。
- 本次 `health` 仍是 exit 0；**源是否可用看 `meta.ok/degraded/down/skipped` 和 `data.results[].status`**，不要只看退出码。
- 健康检查绕过缓存，单源最多 15 秒、0 重试，避免把缓存里的旧结果伪装成“现在可用”。

### 2. 检索

最快路径（OpenAlex + Crossref）：

```bash
$ paper search "CRISPR base editing" --source fastest --limit 3
```

```json
{
  "ok": true,
  "data": {
    "query": "CRISPR base editing",
    "results": [
      {"id": "pmid:30587106", "title": "Web-based design and analysis tools for CRISPR base editing", "year": 2018, "journal": "BMC Bioinformatics", "source": ["openalex"]},
      {"id": "pmid:34012082", "title": "In vivo CRISPR base editing of PCSK9 durably lowers cholesterol in primates", "year": 2021, "journal": "Nature", "source": ["openalex"]},
      {"id": "pmid:31181894", "title": "RiboCas: A Universal CRISPR-Based Editing Tool for Clostridium", "year": 2019, "journal": "ACS Synthetic Biology", "source": ["openalex"]}
    ]
  },
  "meta": {
    "command": "search",
    "count": 3,
    "sources": [
      {"name": "openalex", "status": "ok", "returned": 3, "total": 242084},
      {"name": "crossref", "status": "ok", "returned": 3, "total": 379566}
    ],
    "next": ["paper get pmid:30587106", "paper fulltext pmid:30587106", "paper citations pmid:30587106 --limit 10"]
  }
}
```

`fast` 再加 PubMed：

```bash
$ paper search "protein structure prediction" --source fast --limit 3
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {"id": "pmid:15063647", "title": "Protein Structure Prediction Using Rosetta", "year": 2004, "journal": "Methods in enzymology on CD-ROM/Methods in enzymology"},
      {"id": "pmid:10869041", "title": "The PSIPRED protein structure prediction server", "year": 2000, "journal": "Bioinformatics"},
      {"id": "pmid:11588250", "title": "Protein Structure Prediction and Structural Genomics", "year": 2001, "journal": "Science"}
    ]
  },
  "meta": {
    "count": 3,
    "sources": [
      {"name": "openalex", "status": "ok", "returned": 3},
      {"name": "crossref", "status": "ok", "returned": 3},
      {"name": "pubmed", "status": "ok", "returned": 3}
    ]
  }
}
```

`all` 是默认五源：

```bash
$ paper search "CRISPR base editing" --source all --limit 2
```

```json
{
  "ok": true,
  "meta": {
    "count": 2,
    "sources": [
      {"name": "pubmed", "status": "ok", "returned": 2, "total": 26408},
      {"name": "europepmc", "status": "ok", "returned": 2, "total": 56123},
      {"name": "arxiv", "status": "ok", "returned": 2, "total": 895838},
      {"name": "openalex", "status": "ok", "returned": 2, "total": 242084},
      {"name": "crossref", "status": "ok", "returned": 2, "total": 379566}
    ]
  }
}
```

`biomed` 是预印本场景，**单源失败不会拖垮整体**：

```bash
$ paper search "long COVID" --source biomed --limit 2
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {"id": "pmid:39096925", "title": "Long COVID: a clinical update.", "year": 2024, "journal": "Lancet (London, England)"},
      {"id": "pmid:39326415", "title": "Mechanisms of long COVID and the path toward therapeutics.", "year": 2024, "journal": "Cell"}
    ]
  },
  "meta": {
    "count": 2,
    "sources": [
      {"name": "pubmed", "status": "ok", "returned": 2},
      {"name": "europepmc", "status": "error", "returned": 0},
      {"name": "biorxiv", "status": "ok", "returned": 1},
      {"name": "medrxiv", "status": "ok", "returned": 1}
    ],
    "notes": [
      {"source": "biorxiv", "note": "best_effort: Crossref prefix query, not the native server index"},
      {"source": "medrxiv", "note": "best_effort: Crossref prefix query, not the native server index"}
    ]
  }
}
```

注意 `ok:true` 与 `sources[].status:"error"` 同时存在：这就是“部分成功也是成功”。agent 应该读 `meta.sources` / `meta.notes`，而不是看到 `ok:true` 就假设每个源都成功。

字段投影和渲染：

```bash
$ paper search "CRISPR" --source fastest --limit 2 --fields id,title,year,ids
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {"id": "pmid:26771483", "ids": {"openalex": "W2239190724", "doi": "10.1016/j.cell.2015.12.041", "pmid": "26771483"}, "title": "The Heroes of CRISPR", "year": 2016},
      {"id": "pmid:20559554", "ids": {"openalex": "W2062280978", "doi": "10.1371/journal.pone.0011126", "pmid": "20559554", "pmcid": "PMC2886076"}, "title": "The Small, Slow and Specialized CRISPR and Anti-CRISPR of Escherichia and Salmonella", "year": 2010}
    ]
  }
}
```

`--format md` 给人读：

```text
# Results for “CRISPR”

_openalex: 2, crossref: 2_

1. The Heroes of CRISPR

Eric S. Lander
Cell · 2016 · review
openalex: `W2239190724` · doi: `10.1016/j.cell.2015.12.041` · pmid: `26771483`
OA (bronze) · 685 citations

https://doi.org/10.1016/j.cell.2015.12.041
```

`--format ndjson` 给流式处理：每条记录一行，最后一行是 `_meta`：

```json
{"id":"pmid:26771483","ids":{"openalex":"W2239190724","doi":"10.1016/j.cell.2015.12.041","pmid":"26771483"},"title":"The Heroes of CRISPR","year":2016,...}
{"id":"pmid:20559554","ids":{...},"title":"The Small, Slow and Specialized CRISPR and Anti-CRISPR of Escherichia and Salmonella","year":2010,...}
{"_meta":{"command":"search","count":2,"sources":[...],"fetched_at":"2026-12-05T19:24:55+08:00"}}
```

### 3. 取元数据

DOI 进来，ID 自动合并：

```bash
$ paper get 10.1038/s41586-021-03819-2
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {
        "id": "pmid:34265844",
        "ids": {"openalex": "W3177828909", "doi": "10.1038/s41586-021-03819-2", "pmid": "34265844", "pmcid": "PMC8371605"},
        "title": "Highly accurate protein structure prediction with AlphaFold",
        "year": 2021,
        "journal": "Nature",
        "oa": true,
        "citations": 52131,
        "source": ["openalex", "crossref"]
      }
    ]
  },
  "meta": {"command": "get", "count": 1}
}
```

`--with oa,metrics` 补 OA 位置与 iCite：

```bash
$ paper get PMID:26017442 --with oa,metrics
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {
        "id": "pmid:26017442",
        "title": "Deep learning.",
        "year": 2015,
        "oa": true,
        "license": "cc-by-nc",
        "citations": 113064,
        "ids": {"pmid": "26017442", "doi": "10.1038/nature14539", "openalex": "W2919115771"}
      }
    ]
  }
}
```

批量取。三种写法结果一致：

```bash
$ paper get PMID:26017442 PMC8371605
$ paper get --ids-file ids.txt          # 一行一个 ID
$ paper get - < ids.txt                 # 从 stdin 读；`-` 本身不会被当成 ID
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {"id": "pmid:26017442", "title": "Deep learning."},
      {"id": "pmid:34265844", "title": "Highly accurate protein structure prediction with AlphaFold"}
    ],
    "errors": []
  },
  "meta": {"command": "get", "count": 2}
}
```

`--fields` 同样适用于 `get`：

```bash
$ paper get PMID:26017442 --fields id,title,year,ids
```

```json
{"ok":true,"data":{"results":[{"id":"pmid:26017442","ids":{"pmid":"26017442","doi":"10.1038/nature14539","openalex":"W2919115771"},"title":"Deep learning.","year":2015}],"errors":[]},"meta":{"command":"get","count":1}}
```

### 4. 全文与 PDF

先看目录，避免一次拉全文：

```bash
$ paper fulltext PMC8371605 --outline
```

```json
{
  "ok": true,
  "data": {
    "id": "pmid:34265844",
    "source": "pmc",
    "license": "cc-by",
    "references_count": 84,
    "outline": [
      {"path": "0", "heading": "Abstract", "chars": 1678},
      {"path": "1", "heading": "Main", "chars": 7964},
      {"path": "2", "heading": "The AlphaFold network", "chars": 3391},
      {"path": "3", "heading": "Evoformer", "chars": 3509},
      {"path": "4", "heading": "End-to-end structure prediction", "chars": 3555},
      {"path": "5", "heading": "Training with labelled and unlabelled data", "chars": 2461},
      {"path": "6", "heading": "Interpreting the neural network", "chars": 1763},
      {"path": "7", "heading": "MSA depth and cross-chain contacts", "chars": 2541},
      {"path": "8", "heading": "Related work", "chars": 1076},
      {"path": "9", "heading": "Discussion", "chars": 2599},
      {"path": "10.1", "heading": "Full algorithm details", "chars": 455}
    ]
  },
  "meta": {"command": "fulltext", "count": 1, "next": ["paper fulltext pmid:34265844 --section 0", "paper fulltext pmid:34265844 --section 1", "paper pdf pmid:34265844"]}
}
```

arXiv 同样先目录：

```bash
$ paper fulltext arXiv:1706.03762 --outline
```

```json
{
  "ok": true,
  "data": {
    "id": "arxiv:1706.03762",
    "source": "arxiv",
    "outline": [
      {"path": "0", "heading": "Abstract", "chars": 343},
      {"path": "1", "heading": "Introduction", "chars": 1919},
      {"path": "2", "heading": "Background", "chars": 1816},
      {"path": "3", "heading": "Model Architecture", "chars": 804},
      {"path": "3.1", "heading": "Encoder:", "chars": 702},
      {"path": "3.1.1", "heading": "Decoder:", "chars": 679},
      {"path": "3.2", "heading": "Attention", "chars": 336},
      {"path": "3.2.1", "heading": "Scaled Dot-Product Attention", "chars": 1906}
    ]
  },
  "meta": {"command": "fulltext", "count": 1}
}
```

按节取，`--max-chars` 控制预算：

```bash
$ paper fulltext PMC8371605 --section abstract --max-chars 600
```

```json
{
  "ok": true,
  "data": {
    "source": "pmc",
    "truncated": true,
    "chars": 600,
    "sections": [
      {
        "path": "0",
        "heading": "Abstract",
        "text": "Proteins are essential to life, and understanding their structure can facilitate a mechanistic understanding of their function. Through an enormous experimental effort…"
      }
    ]
  }
}
```

```bash
$ paper fulltext arXiv:1706.03762 --section "Model Architecture" --max-chars 500
```

```json
{
  "ok": true,
  "data": {
    "source": "arxiv",
    "truncated": true,
    "chars": 500,
    "sections": [
      {
        "path": "3",
        "heading": "Model Architecture",
        "text": "Figure 1: The Transformer - model architecture.\n\nMost competitive neural sequence transduction models have an encoder-decoder structure…"
      }
    ]
  }
}
```

`--section` 既接受标题（大小写不敏感），也接受 `0`、`3.2.1` 这样的路径；找不到时 stderr 会列出可用目录。

PDF 先看候选：

```bash
$ paper pdf PMC8371605 --dry-run
```

```json
{
  "ok": true,
  "data": {
    "id": "pmid:34265844",
    "candidates": [
      {"url": "https://www.nature.com/articles/s41586-021-03819-2.pdf", "source": "record"},
      {"url": "https://europepmc.org/articles/PMC8371605?pdf=render", "source": "europepmc"}
    ]
  },
  "meta": {"command": "pdf", "count": 2}
}
```

实际下载（只走合法 OA）：

```bash
$ paper pdf arXiv:1706.03762 --out /tmp/attention.pdf
```

```json
{
  "ok": true,
  "data": {
    "id": "doi:10.48550/arxiv.1706.03762",
    "path": "/tmp/attention.pdf",
    "bytes": 2215244,
    "sha256": "bdfaa68d8984f0dc02beaca527b76f207d99b666d31d1da728ee0728182df697",
    "url": "https://arxiv.org/pdf/1706.03762v7",
    "source": "record",
    "title": "Attention Is All You Need"
  },
  "meta": {"command": "pdf", "count": 1}
}
```

### 5. 引文、指标与核验

```bash
$ paper citations PMID:26017442 --limit 3 --provider openalex
```

```json
{
  "ok": true,
  "data": {
    "id": "pmid:26017442",
    "relation": "citations",
    "provider": "openalex",
    "results": [
      {"id": "doi:10.1016/j.jcp.2018.10.045", "title": "Physics-informed neural networks: A deep learning framework for solving forward and inverse problems involving nonlinear partial differential equations", "year": 2018},
      {"id": "pmid:26819042", "title": "Mastering the game of Go with deep neural networks and tree search", "year": 2016},
      {"id": "pmid:28117445", "title": "Dermatologist-level classification of skin cancer with deep neural networks", "year": 2017}
    ]
  },
  "meta": {"command": "citations", "count": 3, "gaps": null}
}
```

```bash
$ paper references 10.1038/s41586-021-03819-2 --limit 3 --provider openalex
```

```json
{
  "ok": true,
  "data": {
    "relation": "references",
    "provider": "openalex",
    "results": [
      {"id": "doi:10.1109/cvpr.2016.512", "title": "Human Pose Estimation with Iterative Error Feedback", "year": 2016},
      {"id": "pmid:2359125", "title": "Calculation of conformational ensembles from potentials of mena force", "year": 1990},
      {"id": "pmid:11685234", "title": "The way to NMR structures of proteins.", "year": 2001}
    ]
  },
  "meta": {"command": "references", "count": 3}
}
```

```bash
$ paper similar 10.1038/s41586-021-03819-2 --limit 3
```

```json
{
  "ok": true,
  "data": {
    "relation": "similar",
    "provider": "openalex",
    "results": [
      {"id": "pmid:35017726", "title": "Protein structure predictions to atomic accuracy with AlphaFold", "year": 2022},
      {"id": "pmid:31942072", "title": "Improved protein structure prediction using potentials from deep learning", "year": 2020},
      {"id": "pmid:31988401", "title": "A watershed moment for protein structure prediction", "year": 2020}
    ]
  }
}
```

自动 provider 会按可用性回退；这次 `references` 的 Europe PMC 请求失败，但 OpenAlex 仍返回，并在 `meta.gaps` 里留痕：

```json
{"ok":true,"data":{"provider":"openalex","results":[…]}, "meta":{"command":"references","count":2,"gaps":["europepmc: Request failed"]}}
```

指标：

```bash
$ paper metrics PMID:26017442
```

```json
{
  "ok": true,
  "data": {
    "id": "pmid:26017442",
    "source": "icite",
    "citation_count": 18580,
    "relative_citation_ratio": 741.1493977235348,
    "nih_percentile": 100.0,
    "year": 2015,
    "title": "Deep learning."
  },
  "meta": {"command": "metrics", "count": 1}
}
```

核验引用（防止 agent 编造）：

```bash
$ paper verify 10.1038/nature14539 \
  --title "Deep learning" --year 2015 --author "LeCun" --journal Nature
```

```json
{
  "ok": true,
  "data": {
    "input": "10.1038/nature14539",
    "status": "verified",
    "fields": [
      {"field": "title", "expected": "Deep learning", "actual": "Deep learning", "status": "verified"},
      {"field": "year", "expected": 2015, "actual": 2015, "status": "verified"},
      {"field": "author", "expected": "LeCun", "actual": ["Yann LeCun", "Yoshua Bengio", "Geoffrey E. Hinton"], "status": "verified"},
      {"field": "journal", "expected": "Nature", "actual": "Nature", "status": "verified"}
    ],
    "resolved": {"id": "pmid:26017442", "title": "Deep learning", "year": 2015}
  }
}
```

只要有一个字段不匹配，`status` 会变成 `mismatch`，对应字段进入 `fields[].status`；agent 应把 `mismatch` 当成引用不可信。

### 6. 导出与 ID 转换

BibTeX：

```bash
$ paper export PMID:26017442 --style bibtex
```

```bibtex
@article{lecun2015deep,
  title = {Deep learning.},
  author = {LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},
  journal = {Nature},
  year = {2015},
  volume = {521},
  number = {7553},
  pages = {436--444},
  doi = {10.1038/nature14539},
  url = {https://pubmed.ncbi.nlm.nih.gov/26017442/}
}
```

RIS（节选）：

```bash
$ paper export PMID:26017442 --style ris
```



```text
TY  - JOUR
TI  - Deep learning.
AU  - LeCun, Yann
AU  - Bengio, Yoshua
AU  - Hinton, Geoffrey
JO  - Nature
PY  - 2015
DA  - 2015-05-28
VL  - 521
IS  - 7553
SP  - 436
EP  - 444
DO  - 10.1038/nature14539
UR  - https://pubmed.ncbi.nlm.nih.gov/26017442/
ER  -
```

CSL-JSON（节选）：

```json
[
  {
    "id": "pmid:26017442",
    "type": "article-journal",
    "title": "Deep learning.",
    "author": [{"family": "LeCun", "given": "Yann"}, {"family": "Bengio", "given": "Yoshua"}, {"family": "Hinton", "given": "Geoffrey"}],
    "issued": {"date-parts": [[2015]]},
    "container-title": "Nature",
    "volume": "521",
    "issue": "7553",
    "page": "436-444",
    "DOI": "10.1038/nature14539"
  }
]
```

NBIB（节选）：

```text
PMID- 26017442
TI  - Deep learning.
AB  - Deep learning allows computational models that are composed of multiple processing layers…
```

写文件：

```bash
$ paper export PMID:26017442 --style bibtex --out refs.bib
```

```json
{"ok":true,"data":{"style":"bibtex","count":1,"path":"refs.bib","failed":[]},"meta":{"command":"export","count":1,"failed":0}}
```

`convert` 做 ID 互转，不取全文：

```bash
$ paper convert 10.1038/nature14539 PMID:26017442 arXiv:1706.03762
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {"input": "10.1038/nature14539", "status": "ok", "ids": {"openalex": "W2919115771", "doi": "10.1038/nature14539", "pmid": "26017442"}, "title": "Deep learning", "year": 2015, "sources": ["openalex", "crossref"]},
      {"input": "26017442", "status": "ok", "ids": {"pmid": "26017442", "doi": "10.1038/nature14539", "openalex": "W2919115771"}, "title": "Deep learning.", "year": 2015, "sources": ["pubmed", "openalex"]},
      {"input": "1706.03762", "status": "ok", "ids": {"arxiv": "1706.03762", "openalex": "W2626778328", "doi": "10.48550/arxiv.1706.03762"}, "title": "Attention Is All You Need", "year": 2017, "sources": ["arxiv", "openalex"]}
    ]
  },
  "meta": {"command": "convert", "count": 3}
}
```

### 7. MeSH 与临床试验

```bash
$ paper mesh "diabetes mellitus" --limit 2
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {"ui": "D003920", "name": "Diabetes Mellitus", "record_type": "descriptor", "tree_numbers": ["C18.452.394.750", "C19.246"], "pubmed_query": "\"Diabetes Mellitus\"[MeSH Terms]"},
      {"ui": "D003924", "name": "Diabetes Mellitus, Type 2", "record_type": "descriptor", "tree_numbers": ["C18.452.394.750.149", "C19.246.300"]}
    ]
  },
  "meta": {"command": "mesh", "count": 2}
}
```

`--id` 接受 descriptor UI；CLI 会先用 `esearch` 把它解析成内部 UID，再取 `esummary`：

```bash
$ paper mesh --id D003920
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {
        "ui": "D003920",
        "name": "Diabetes Mellitus",
        "record_type": "descriptor",
        "tree_numbers": ["C18.452.394.750", "C19.246"],
        "scope_note": "A heterogeneous group of disorders characterized by HYPERGLYCEMIA and GLUCOSE INTOLERANCE.",
        "pubmed_query": "\"Diabetes Mellitus\"[MeSH Terms]"
      }
    ]
  }
}
```

临床试验检索：

```bash
$ paper trial search melanoma --status RECRUITING --limit 2
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {"nct": "NCT01776905", "title": "In Vivo Real-time Detection of Circulating Melanoma Cells", "status": "RECRUITING", "phases": []},
      {"nct": "NCT06529822", "title": "Personalized Cancer Vaccine (PCV) Strategy in Patients With Solid Tumors and Molecular Residual Disease", "status": "RECRUITING", "phases": ["PHASE1"]}
    ]
  },
  "meta": {"command": "trial search", "count": 2, "next": ["paper trial get NCT01776905", "paper trial get NCT06529822"]}
}
```

临床试验详情：

```bash
$ paper trial get NCT04280705
```

```json
{
  "ok": true,
  "data": {
    "results": [
      {
        "nct": "NCT04280705",
        "title": "Adaptive COVID-19 Treatment Trial (ACTT)",
        "status": "COMPLETED",
        "phases": ["PHASE3"],
        "enrollment": 1062,
        "sponsor": "National Institute of Allergy and Infectious Diseases (NIAID)",
        "primary_outcomes": [ … 4 条 … ],
        "locations": [ … 60 条 … ]
      }
    ]
  },
  "meta": {"command": "trial get", "count": 1}
}
```

`trial get` 是记录型命令里最重的一个：这条 ACTT 试验完整 JSON 有 42,935 bytes；上面只保留了关键字段。需要进一步省 token 时用 `paper trial get NCT04280705 --fields nct,title,status,enrollment`。

### 8. 自发现、配置与缓存

```bash
$ paper sources
```

返回 12 行源能力矩阵。前 4 行：

```json
{
  "ok": true,
  "data": {
    "results": [
      {"name": "pubmed", "capabilities": ["search", "get"], "auth": "email recommended (NCBI_API_KEY raises 3/s to 10/s)", "rate_limit": "3 req/s; 10 req/s with key", "coverage": "biomedicine, MEDLINE"},
      {"name": "europepmc", "capabilities": ["search", "get", "fulltext", "citations", "references"], "auth": "none", "rate_limit": "~5 req/s", "coverage": "biomedicine + preprints + PMC full text"},
      {"name": "arxiv", "capabilities": ["search", "get", "fulltext"], "auth": "none", "rate_limit": "1 req/3 s", "coverage": "preprints (physics, CS, math, biology)"},
      {"name": "openalex", "capabilities": ["search", "get", "citations", "references", "similar"], "auth": "optional OPENALEX_API_KEY", "rate_limit": "~10 req/s", "coverage": "all disciplines, OA links, citation graph"}
    ]
  },
  "meta": {"command": "sources", "count": 12}
}
```

```bash
$ paper schema search
```

```json
{
  "ok": true,
  "data": {
    "name": "paper search",
    "args": [
      {"name": "query", "type": "str", "required": false, "nargs": "?", "default": ""},
      {"name": "source", "type": "str", "required": false, "default": "all", "help": "all|fast|fastest|biomed or comma-separated source names."},
      {"name": "limit", "type": "int", "required": false, "default": 10},
      {"name": "sort", "type": "str", "required": false, "choices": ["relevance", "citations", "date"], "default": "relevance"},
      {"name": "year_from", "type": "str", "required": false, "help": "YYYY or YYYY-MM-DD."}
    ]
  }
}
```

`paper schema trial search` 的专属参数：

```json
{"ok":true,"data":{"name":"paper trial search","args":[{"name":"query","type":"str","required":false,"nargs":"?","default":""},{"name":"cond","type":"str","required":false},{"name":"intr","type":"str","required":false},{"name":"status","type":"str","required":false},{"name":"phase","type":"str","required":false},{"name":"sponsor","type":"str","required":false},{"name":"limit","type":"int","required":false,"default":10},{"name":"offset","type":"int","required":false,"default":0}]},"meta":{"command":"schema"}}
```

配置：

```bash
$ paper config init
```

```json
{"ok":true,"data":{"path":"~/.config/paper-cli/config.json","next":"edit it and set PAPER_CLI_EMAIL"},"meta":{"command":"config init"}}
```

```bash
$ paper config show
```

```json
{
  "ok": true,
  "data": {
    "email": "",
    "unpaywall_email": "",
    "ncbi_api_key": "",
    "s2_api_key": "",
    "openalex_api_key": "",
    "cache_dir": "~/Library/Caches/paper-cli",
    "cache_enabled": true,
    "timeout": 20.0,
    "retries": 2,
    "doh": "auto",
    "config_path": "~/.config/paper-cli/config.json"
  }
}
```

缓存：

```bash
$ paper cache stats
```

```json
{"ok":true,"data":{"dir":"~/Library/Caches/paper-cli","enabled":true,"entries":77,"bytes":2435295},"meta":{"command":"cache stats"}}
```

```bash
$ PAPER_CLI_CACHE_DIR=/tmp/paper-cache paper cache clear
```

```json
{"ok":true,"data":{"removed":0,"dir":"/tmp/paper-cache"},"meta":{"command":"cache clear"}}
```

`cache clear` 只清指定目录；上例用临时目录是为了不碰真实缓存。

`paper skill --path` 给出包内 playbook 的绝对路径，方便 agent 直接 Read：

```json
{"ok":true,"data":{"path":".../src/paper_cli/SKILL.md"},"meta":{"command":"skill"}}
```

### 9. 错误路径

错误写 stderr，stdout 为空；下表是实测的退出码与错误类型：

| 命令 | exit | `error.type` | 输出 |
|---|---:|---|---|
| `paper get not-an-id` | 2 | `validation` | `Unrecognized identifier: not-an-id`，hint 列出 DOI/PMID/PMCID/arXiv/OpenAlex/NCT |
| `paper fulltext PMC8371605 --section nope` | 2 | `validation` | `Section not found: nope`，hint 列出 `0 Abstract; 1 Main; …` |
| `paper trial get NCT99999999` | 3 | `not_found` | `Trial not found: NCT99999999` |
| `paper trial get NCT00000000` | 5 | `upstream` | HTTP 400 `Parameter \`nctId\` has incorrect format`（格式非法，不是不存在） |
| `paper search test --source mesh` | 2 | `validation` | `Source mesh does not support search`，hint 指向 `paper mesh` / `paper trial search` |
| `paper search ""` | 2 | `validation` | `A search query is required` |

一个完整 stderr 例子：

```json
{
  "ok": false,
  "error": {
    "type": "validation",
    "subtype": "invalid_argument",
    "message": "Unrecognized identifier: not-an-id",
    "hint": "Use DOI (10.x/...), PMID (123), PMCID (PMC123), arXiv (2401.12345), OpenAlex (W123), or NCT (NCT12345678).",
    "param": "ids"
  }
}
```

`NCT99999999` 与 `NCT00000000` 的对比值得注意：前者格式合法但不存在，走 `not_found`；后者格式非法，直接是上游 400，所以是 `upstream`。agent 不应该把两者都当成“没找到”。

### 实测结论

- 所有正常命令均 exit 0；参数/ID/节名错误按 `validation`/`not_found`/`upstream` 分开。
- 本次单元测试：**42 passed, 3 skipped**（3 个 live 测试默认跳过）。
- `health` 在这次网络下是 `10 ok / 1 degraded / 0 down / 1 skipped`；Semantic Scholar 429、Unpaywall 未配邮箱，属于可解释状态。
- 检索结果是活的：同样的 query 在不同时间可能返回不同数量、不同引用数；上表是 2026-12-05 的快照，不是固定 fixture。
- 部分源失败（例如 `biomed` 里的 Europe PMC）不会让整次检索失败；看 `meta.sources`、`meta.gaps`、`data.errors`。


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

> 发行包改名不改变配置/缓存目录：仍是 `paper-cli`，避免已有配置和缓存失效。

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
