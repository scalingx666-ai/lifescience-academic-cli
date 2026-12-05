# vendor/upstream

这里只放**阅读参考**用的上游 clone，不参与构建、不被 `lifescience-academic-cli` 导入，也不提交到本仓库（见根目录 `.gitignore`）。

重新拉取：

```bash
mkdir -p vendor/upstream
cd vendor/upstream

git clone --depth 1 https://github.com/openags/paper-search-mcp.git
git clone --depth 1 https://github.com/andybrandt/mcp-simple-pubmed.git
git clone --depth 1 https://github.com/cyanheads/pubmed-mcp-server.git
git clone --depth 1 https://github.com/u9401066/pubmed-search-mcp.git
git clone --depth 1 https://github.com/tuigoku1212/biomed-mcp.git
git clone --depth 1 https://github.com/beita6969/ScienceClaw.git
git clone --depth 1 https://github.com/genomoncology/biomcp.git
git clone --depth 1 https://github.com/wp-a/nature-academic-search.git
git clone --depth 1 https://github.com/larksuite/cli.git lark-cli
```

每个仓库的可复用点、接口细节和坑，见 [`../docs/upstream-notes.md`](../docs/upstream-notes.md)。
