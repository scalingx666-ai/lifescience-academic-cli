# 上游代码精读笔记

八个论文/生物医学检索项目 + `larksuite/cli` 的逐仓库阅读结论。重点不是复述 README，而是记录**能直接搬进 CLI 的接口、字段、限流和坑**。

阅读基准（均为 `--depth 1` 克隆时的 HEAD）：

| 目录 | 语言/形态 | 主要价值 |
|---|---|---|
| `paper-search-mcp` | Python，MCP + CLI | 多源连接器与 OA 回退链最全 |
| `mcp-simple-pubmed` | Python，MCP | E-utilities 最小实现、PMC 全文 |
| `pubmed-mcp-server` | TypeScript，MCP | PubMed 能力最完整（12 工具） |
| `pubmed-search-mcp` | Python，MCP | 研究工作区、46 工具、证据账本 |
| `biomed-mcp` | Python，MCP | 干净的 typed 工具、CT.gov/UniProt/openFDA |
| `ScienceClaw` | TS/Python，Agent 系统 | arXiv LaTeX 全文、Skill/Operator 设计 |
| `biomcp` | Rust，CLI+MCP | **最接近目标**：单二进制的 agent CLI 语法 |
| `nature-academic-search` | Python，MCP + CLI | 去重、引用核验、引文图谱、导出 |
| `lark-cli` | Go，官方 CLI | JSON envelope、错误契约、schema、Skill |

---

## 1. paper-search-mcp（openags）

**结构**：`paper_search_mcp/academic_platforms/*.py` 每个源一个 `PaperSource`；`server.py` 暴露
`search_papers` + 每源 `search_* / download_* / read_*`；`cli.py` 另有一套 argparse。

**可复用**

- 统一 `Paper` 模型字段：`paper_id/title/authors/abstract/doi/published_date/pdf_url/url/source/citations/references/extra`。见 `paper_search_mcp/paper.py`。
- 源注册表 + 预设：`ALL_SOURCES` 22 个、`FAST_SOURCES`（openalex/crossref/arxiv/pubmed/europepmc）、`FASTEST`（openalex/crossref）；命令行 `-s fast/fastest/all`。
- 跨源去重键：DOI 优先，其次 `title|authors`，最后 `paper_id`（`cli.py:_paper_unique_key`）。
- 排序键：`citations`、`date` 均有健壮解析（非法值排后）。
- OA 回退链：源内下载 → OpenAIRE/CORE/Europe PMC/PMC 发现 → Unpaywall DOI 解析 → 可选 Sci-Hub（`server.py:download_with_fallback`）。**我们只保留合法 OA 段，不做 Sci-Hub。**
- OpenAlex 单跳关系：只接受 DOI/OpenAlex ID，拒绝标题；请求预算（max_pages/max_requests/timeout），不自动重试 429（`openalex_relations.py`）。
- arXiv 合规：单连接、每 3 秒 1 请求、HTTP 200 也可能返回 `Rate exceeded.`（`arxiv.py`）。
- Europe PMC 搜索参数：`pageSize`、`resultType=core`、`cursorMark`。
- PMC 全文章节抽取：`sections.py` 的 section 标签与页码范围思路（我们做 JATS 版）。

**坑**

- PubMed 连接器只抓 `PubDate/Year`，会丢月份；摘要不保留 `Label`；无 PMCID/MeSH。
- `Paper.to_dict()` 把 list 序列化成 `"; "` 字符串，agent 不好用。
- 各源单独实现，重复代码多；CLI 与 MCP 工具是两套。

---

## 2. mcp-simple-pubmed（andybrandt）

**结构**：`pubmed_search.py`（Bio.Entrez）、`fulltext_client.py`、`pubmed_fetch.py`、`server.py`。

**可复用**

- PubMed 必填 `email`；无 key 3 req/s，有 key 10 req/s（README）。
- 全文路径：`elink(dbfrom=pubmed, db=pmc)` 只认 `LinkName='pubmed_pmc'`，**不能取 `pubmed_pmc_refs`**（那是引用它的文章）；再 `efetch(db=pmc, rettype=xml)` 分页拉取（`fulltext_client.py`）。
- 校验返回 PMC 文章的 PMID 与请求 PMID 一致，防止 elink 串号（`PmidMismatchError`）。
- XML 全文对 LLM 比纯文本更有结构信息（README 的实践结论）。

**坑**

- 依赖 Biopython；没有统一错误模型；工具返回大段 XML，token 消耗高。

---

## 3. pubmed-mcp-server（cyanheads）

**结构**：TypeScript，12 工具：search/fetch/fulltext/europepmc search+fetch/ citation metrics/format citations/find related/ spell check/ lookup mesh/ lookup citation/ convert ids；`src/services/ncbi`、`europe-pmc`、`icite`。

**可复用（能力清单）**

- `pubmed_search_articles`：完整 PubMed 语法 + 结构化过滤 + 日期范围；返回 `totalCount`、`effectiveQuery`、`appliedFilters`、`notice`（字段被忽略、短语被拆词等）。
- `pubmed_fetch_articles`：最多 200 个 PMID；摘要、作者、期刊、DOI、出版类型、语言、撤稿/更正提示、MeSH、化学物、grant、investigators、dataBanks。
- `pubmed_fetch_fulltext`：PMID/PMCID/DOI 混传，先 PMC → Europe PMC → Unpaywall；`viaSource` 标注来源；`overLimit`。
- `pubmed_fetch_citation_metrics`：NIH iCite，RCR、NIH percentile、citation count。
- `pubmed_format_citations`：APA/MLA/BibTeX/RIS/Vancouver。
- `pubmed_find_related`：similar / citing / references。
- `pubmed_spell_check`：ESpell。
- `pubmed_lookup_mesh`：descriptor/supplementary/qualifier，tree numbers、scope note、entry terms、可检索子句。
- `pubmed_lookup_citation`：ECitMatch 批量解析残缺引用（≤25）。
- `pubmed_convert_ids`：PMC ID Converter（DOI/PMID/PMCID 互转）。

**接口细节**

- E-utilities GET/POST 阈值 2000 字符；POST 用于长查询（`api-client.ts`）。
- iCite：`https://icite.od.nih.gov/api/pubs?pmids=1,2&fl=...`。
- ID Converter：`https://pmc.ncbi.nlm.nih.gov/tools/idconv/api/v1/articles/`（注意不是 www.ncbi.nlm.nih.gov）。
- 错误分层：`ncbi_unreachable` / `icite_invalid_response` / `fetch-failed`，可重试与不可重试分开。

**坑**

- 工具粒度太细，agent 需要读很长的工具描述；我们对内合并为 `search/get/fulltext/citations/...`，细节放 flags。
- 部分能力（ECitMatch、MeSH、iCite）需要额外端点，但都免费。

---

## 4. pubmed-search-mcp（u9401066）

**结构**：`src/pubmed_search`，46 个 MCP 工具 + 研究工作区 + 证据账本 + 本地 MeSH。

**可复用（产品思路）**

- `unified_search`：一个入口做多 provider 检索，返回每个源的 `search_status`、`broadening`（低精度策略补位要披露）。
- `search_run/v1` 账本：记录原始参数、结果、可回放（`replay_search`）。
- `fulltext_plan` / `register_fulltext`：先规划全文路径，再登记实际读了什么。
- `evidence_check` / `evidence_ledger`：把“读到的证据”与“引用”绑定。
- 筛选器：age group、article type、language、sex、species、clinical query、ICD mapping。
- 本地 MeSH（约 65 MB）把查询从 ~4x 时间降下来；我们 v1 不内置大词表，用 NCBI MeSH API + 缓存。
- 导出：PRISMA-S 记录、RIS/CSV、pipeline screening。

**坑**

- 46 工具对 agent 是负担；很多工具是“工作流状态机”，不适合一次性 CLI。我们只吸收 `unified_search` 的**每源状态**与 `export`，不做持久工作区。

---

## 5. biomed-mcp（tuigoku1212）

**结构**：`src/biomed_mcp`，9 个只读工具：PubMed search/abstract、Europe PMC search/fulltext、ClinicalTrials search/get、UniProt search/get、openFDA label。

**可复用**

- 输出模型：每个工具都有 input/output JSON Schema，记录带 `source` 和可引用 `url`；错误是 plain-language，不崩溃。
- 文本清理：`clean()`、`clean_lines()`、`truncate()`；结构化摘要保留 section。
- Europe PMC 全文：JATS → Markdown-ish（title、abstract、编号 sections、可选 tables/figures/references），按 `max_chars` 截断。
- ClinicalTrials v2：`fields` 只取 summary 需要的 module，避免 200 KB 级响应；`pageToken` 分页；`query.cond`/`query.intr`/`filter.overallStatus`。
- UniProt：`fields` 投影 + `reviewed` + `organism`；FASTA URL。
- openFDA：`search=<field>:<value>`、`limit`；标签 section 去标题/占位符。
- 缓存 + 限流：`_cache.py`、`ratelimit.py`（每源独立）。

**坑**

- 只读、无引文图谱；PubMed 与 EPMC 的 ID 未合并。

---

## 6. ScienceClaw（beita6969）

**结构**：大型 agent 系统（OpenClaw 网关），`mcp-servers/arxiv-latex-mcp`、`mcp-servers/chembl-mcp`，`packages/scienceclaw` 是 Skills/Operators 运行时。

**可复用**

- `arxiv-latex-mcp`：arXiv LaTeX 源码 → 扁平化 prompt；`list_paper_sections` / `get_paper_section` 先列目录再取节，**对长文非常省 token**。这是 `paper fulltext --outline/--section` 的直接依据。
- Skill/Operator 的“typed contract + replay 验证”思想：CLI 的每个能力也应有稳定输入/输出契约，便于 agent 组合。
- 多模态科研工具（ChemBL 等）远超论文检索范围，v1 不纳入。

**坑**

- 仓库 172 MB，大部分是资产/权重；不适合作为依赖。
- LaTeX 解析依赖第三方 `arxiv_to_prompt`，我们不引入。

---

## 7. biomcp（genomoncology）

**结构**：Rust 单二进制，`src/cli/*` 按实体分模块；同一套命令同时是 MCP server。

**可复用（CLI 语法，最重要）**

- 顶层动词：`search <entity>`、`get <entity>`、`list <entity>`、`health`、`skill`、`cache`、`mcp`。
- 全局 `--json`（默认 Markdown，agent 加 `--json`）；`--no-cache`；`--disable-sources`。
- 文章检索参数：`-k/--keyword`、`--gene/--disease/--drug/--author`、`--date-from/--date-to`、`--type`、`--open-access`、`--no-preprints`、`--exclude-retracted`、`--sort date|citations|relevance`、`--limit`、`--offset`、`--source`、`--max-per-source`、`--debug-plan`。
- 输出带 `next_commands`（下一步可执行命令），这是 agent CLI 的关键。
- `biomcp skill list` / `biomcp skill <slug>`：把工作流当一等公民。
- `biomcp health --apis-only`：先探测源可用性。
- `biomcp list gene`：能力发现。
- 分页/去重/排名：federated search 每源配额、跨源 ID 去重、混合排序权重（lexical/semantic/citation/source position）。

**坑**

- 72 个源、实体极多，超出论文 CLI 范围；Rust 编译成本高。我们借语法，不借实现。

---

## 8. nature-academic-search（wp-a）

**结构**：`src/nature_academic_search`，MCP + CLI；`sources/` 7 个适配器；`search.py` 去重；`verification.py` 核验；`graph.py` 引文图；`conversion/converters.py` 导出；`SKILL.md` 是中文 agent 指南。

**可复用**

- 默认源：crossref、pubmed、arxiv、openalex、europe_pmc；semantic_scholar 仅显式/enrich。
- 来源能力矩阵：`SOURCE_CAPABILITIES`（search/lookup/type_filter/citation/mesh/enrich）。
- 去重：先按强 ID 并查集合并；标题+年份只在**没有冲突 ID**时合并（`search.py:deduplicate_records`）。这个细节很重要。
- 结果返回 `sources_queried/succeeded/skipped/errors`；部分失败仍算成功。
- `verify`：按 `expected` 逐字段输出 `verified/mismatch/not_found/manual_needed`。
- 引文图：`include_relations=true`，`relation=references|cited_by|both`，`depth=1`（默认）或 2，保留边与来源缺口。
- `get_citation` 只格式化已解析论文；NCT 不生成论文引用。
- 导出：nbib/ris/bib/enw。
- CLI：`search`、`verify`、`preflight`、`citation`、`workflow run`。

**坑**

- CLI 输出是裸 JSON，没有 `ok` envelope / 稳定错误码。
- 只有 7 个源，全文能力弱（Europe PMC + PMC 为主）。
- 去重后没有“每源贡献”字段，排查困难。

---

## 9. lark-cli（larksuite）——agent CLI 的契约范本

**三层命令**：`+shortcut`（人类/agent 友好）→ 自动生成的 API 命令 → `api` 原始调用。我们只做第一层，但保留 `schema` 作为第二层的发现机制。

**硬契约**

- 默认 `--format json`；成功 stdout、失败 stderr；成功 `{ok:true,data,meta}`，失败 `{ok:false,error:{type,subtype,code,message,hint,retryable,retry_after_seconds,...}}`。
- 退出码按错误类别固定：validation 2、auth/config 3、network 4、internal 5、policy 6、confirmation 10。
- `ok` 是唯一成功判据，不能用 `code == 0`。
- `schema [path]` 输出参数、类型、scope，agent 可自发现。
- `--dry-run` 预览有副作用的请求。
- `--page-all / --page-limit / --page-delay` 统一分页。
- Skill 目录：`skills/<domain>/SKILL.md`，always-needed 决策放 SKILL，条件性 HOW 放 references；affordance 文档只讲“何时用/避免/前置条件/示例”，不重复 flag 描述。
- 错误 hint 必须是**可执行的下一步命令**，而不是解释。

**我们直接采用的**

`ok` envelope、stderr 错误、退出码、`schema`、`--dry-run`、`meta.next` 可执行提示、Skill 文档分层。

---

## 跨仓库结论 → 本 CLI 的取舍

1. **一个入口，而不是 46 个工具**：`search/get/fulltext/citations/references/similar/verify/export` + 少量辅助命令。
2. **默认 JSON envelope**，`--format md|text|ndjson` 只服务人类。
3. **每源状态必须披露**；部分失败不掩盖。
4. **ID 归一化 + 跨源去重**是核心价值；去重要保守，冲突 ID 不合并。
5. **全文按节取**，默认给 outline + 预算截断，避免一次性灌 170 KB XML。
6. **只做合法 OA**：Unpaywall/OpenAlex/EPMC/PMC/arXiv；不做 Sci-Hub。
7. **限流与重试按源配置**；arXiv 3 秒、NCBI 3/10 rps、S2 无 key 时降级。
8. **agent 可自发现**：`paper schema`、`paper sources`、`paper health`、`meta.next`。
9. **零运行时依赖**（纯标准库），安装即用；PDF 文本抽取作为可选 extra。
