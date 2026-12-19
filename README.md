# paper-fetcher

[南京大学 NJU 使用指南](#nju) · [HKU 登录](#将来有-hku-权限时) · [常见问题](FAQ.md)

## 科研用途免责声明 / Research use disclaimer

**本项目仅用于科研**，旨在探索 AI Agent 如何检索文献并核对原文证据。请勿将本项目用作文献爬虫、绕过访问控制或未经许可批量下载论文。

即使你能通过机构账号阅读全文，也请在自动下载或将正文发送给 AI 模型前，确认所在机构的规定和出版商的许可条款允许相应用途。

**This project is intended solely for research** into how AI agents search scholarly literature and verify claims against the original text. Do not deploy it as a web crawler, bypass access controls, or download papers in bulk without permission.

Institutional access to an article does not by itself authorize automated downloads or sharing the text with an AI model. Check your institution’s rules and the publisher’s license before use.

## Codex · 无账号快速开始

需要 Git 和 Python 3.10 以上版本（推荐 3.12）。在准备存放项目的目录中运行以下命令。

```bash
git clone --single-branch --branch codex/deepseek-harness https://github.com/te5555/paper-fetcher-ds.git
cd paper-fetcher-ds
python3 -I scripts/setup_codex.py --install
```

用 `python3 --version` 检查版本。如果 macOS 的 `python3` 仍指向 3.9，可将命令中的 `python3` 换成已安装的 `python3.13`。Windows 可使用 `py -3`。

脚本在当前仓库创建 `.venv`，安装依赖并通过真实的 MCP stdio 连接检查三个工具。检查成功后，才将 `hkupapers` 注册到项目的 `.codex/config.toml`。无需 HKU 账号、Chrome 或 Unpaywall 邮箱。

在 Codex 中打开这个仓库，确认信任项目后重新打开会话。可在项目目录运行 `codex mcp get hkupapers` 查看配置，也可在 Codex CLI 中用 `/mcp` 检查工具。配置仅对这个项目生效，参见 [Codex MCP 配置说明](https://developers.openai.com/codex/mcp/)。

试着把这段话发给 Codex。

> 使用 hkupapers 的 get_paper_metadata（source="crossref"）核对 DOI 10.3390/ma12213565，再用 fetch_paper（format="json"）获取论文。先报告 status、source 和 access_issue。只有拿到全文并找到原文依据时，才根据表 5 和表 6 比较混凝土强度，标明试验条件、单位和表号。无法核对的数值请留空。

- 默认只尝试公开来源，包括 DOI 跳转后的文章网页、公开 PDF 和 arXiv。提供邮箱后还会查询 Unpaywall。公开模式不启动 HKU 登录，不复用标记为机构来源的全文缓存。公开可访问并不代表拥有再分发许可。
- `search_papers` 用于发现候选文献，`get_paper_metadata` 用于核对文献信息。两者都支持 `source="crossref"`。全文需逐篇调用 `fetch_paper`。
- `full_text` 表示正文通过启发式检查，仍需核对原文、版本和单位。PDF 表格可能丢失行列关系。`preview`、`metadata_only` 和 `unavailable` 均不能作为已读全文的证据。遇到 `doi_mismatch` 时请核对目标文献。
- 每位使用者都应运行安装脚本生成自己的本机路径。项目配置和虚拟环境已被 Git 忽略。Codex 使用本机的 `~/.hku-paper-codex/data` 保存设置、缓存和下载文件。请勿共享个人目录或登录信息。

<a id="nju"></a>

## 南京大学 NJU

首次使用时，先按上方说明克隆 `codex/deepseek-harness` 分支，在仓库根目录运行以下命令。

```bash
python3 -I scripts/setup_codex.py --install --institution nju
```

已有虚拟环境时，直接用 `python3 -I scripts/setup_codex.py --institution nju` 切换。重新打开受信任项目中的 Codex 会话。为兼容已有配置，MCP 服务名仍是 `hkupapers`。用 `codex mcp get hkupapers` 检查 `PAPER_FETCHER_INSTITUTION` 为 `nju`。要切回默认模式，用 `--institution public`。

### 检索和获取正文

> 请用 hkupapers 搜索再生骨料混凝土文献，用 Crossref 核对 DOI。先对 10.3390/ma12213565 调用 fetch_paper，设置 format="json"。报告正文来源和获取状态。只有能核对原文时才报告试验数值。若返回 manual_access，请把论文链接和南大访问说明交给我，不要代为登录或下载。

- NJU 模式优先按 DOI 查找本人授权的本地导入，再检查公开缓存和开放来源。支持 arXiv。没有邮箱时，按 Crossref 的正式发表版本许可核对开放获取状态。有 Unpaywall 邮箱时，优先检查其标明的开放版本。
- 校园 IP 或 VPN 可能使订阅文章无需登录即可打开。NJU 模式不会直接下载任意输入的网址。请优先使用 DOI。缺少开放依据时返回已获元数据、`access_issue` 和 `manual_access`，即使校内网络能打开全文。开放许可元数据可能缺失，`no_verified_open_access` 不代表文章一定付费。
- 参照[南大 CARSI 指南](https://lib.nju.edu.cn/info/1012/2764.htm)在出版商网站选择机构登录和 Nanjing University，或使用[学校 VPN](https://itsc.nju.edu.cn/96/40/c21521a628288/pagem.htm)。按[南大图书馆使用规定](https://lib.nju.edu.cn/info/1066/3113.htm)，请本人手动获取有权访问的单篇订阅 PDF。不要让 Agent 登录、接收 Cookie 或自动下载订阅资源。
- 公开检索、许可核对和本地 PDF 处理无需南大账号。真实的订阅访问受学校权限与资源许可限制。脚本不会替你验证订阅。

### 在本机核对、授权和撤销单篇 PDF

在个人终端执行以下命令。把路径和 DOI 换成自己的文件和论文。Windows 下将 `.venv/bin/python` 换成 `.venv\Scripts\python.exe`。

```bash
.venv/bin/python -I -m paper_fetcher.cli nju-import "/path/to/paper.pdf" --doi 10.3390/ma12213565
```

默认仅离线校验，不保存正文、不更改授权。加 `--text` 可在终端查看带页码文本。若文件中没有可识别的 DOI，本人核实后可用 `--confirm-doi`。明确的 DOI 冲突无法覆盖。文件限 64 MiB，需要可提取的文字。短文、扫描件和部分版式可能校验失败。

**只有在资源许可允许向所用模型提供正文、且你同意时**，才在个人终端执行授权命令。授权后，使用同一份 NJU 配置的 MCP 客户端可按 DOI 读取整篇文本。

```bash
.venv/bin/python -I -m paper_fetcher.cli nju-import "/path/to/paper.pdf" --doi 10.3390/ma12213565 --allow-mcp
```

随后调用 `fetch_paper` 时，`source="local_pdf"` 表示使用了已授权的导入。`pdf_pages` 是物理页数。可用 `read_imported_page(doi="10.3390/ma12213565", page=11)` 单独核对第 11 页的表 5。页码从 1 开始，可能与期刊印刷页码不同。表格的行列仍需对照原 PDF 核实。

撤销授权会删除本地保存的该篇导入文本。原 PDF 和已发出的模型消息不会被删除。

```bash
.venv/bin/python -I -m paper_fetcher.cli nju-forget 10.3390/ma12213565
```

NJU 数据默认存放在 `~/.hku-paper-codex/nju`，与 HKU 分开。导入文本保存在其 `imports` 目录，切换模式或清理普通缓存不会撤销授权。其他 stdio MCP 客户端可设置 `PAPER_FETCHER_INSTITUTION=nju`，启动 `.venv/bin/python -I -m paper_fetcher.mcp_server`。若自定义 `PAPER_FETCHER_HOME`，请确保 MCP 和导入命令使用同一目录。独立 CLI 的通用 `fetch` 也需要显式设置 `PAPER_FETCHER_INSTITUTION=nju`。

### 将来有 HKU 权限时

只有在本人有权访问且资源许可允许相关用途时，才在项目根目录运行以下命令。使用 Chrome 在学校页面自行完成认证。不要把密码、验证码或 Cookie 发给 Agent。

```bash
python3 -I scripts/setup_codex.py --enable-hku --login
```

登录成功后重新打开 Codex 会话。Codex 仍会优先检查公开来源。会话过期时可重复上述命令。要切回仅公开来源，运行 `python3 -I scripts/setup_codex.py` 后重开会话。这不会删除本机已保存的数据。

HKU 登录与会话过期流程已用模拟响应测试，尚未用真实账号验证。实际可用性取决于学校订阅、出版商页面和许可条款。请遵守 [HKU Libraries 使用规定](https://www.lib.hku.hk/general/warning.html)，避免系统性下载，在将订阅正文交给模型前确认许可。

## DeepSeek Harness · HKU

[中文安装指南](deepseek_harness/README.md) · [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)

Run the local installer from this checkout with Python 3.10+ (3.12 recommended). It creates a separate environment, checks MCP discovery and prints the local bundle path. No Claude Code installation is needed.

```bash
cd deepseek_harness
python install.py
# Optional, for HKU subscription access via Chrome
python install.py login
```

Use the printed instructions to register the bundle in your local Harness profile. Search and metadata tools default to Semantic Scholar. Pass `source="crossref"` to choose Crossref explicitly. The HKU login applies to individual full-text requests. The installer keeps its login and cache under `~/.hku-paper-dsh/data` and leaves the default CLI configuration intact.

## Overview

An MCP server and CLI tool for fetching academic paper full texts. Use it with Codex, DeepSeek Harness, [Claude Code](https://docs.anthropic.com/en/docs/claude-code) or another stdio MCP host.

## How It Works

For a DOI, paper-fetcher checks the local cache and queries Unpaywall if an email is configured. In public and HKU modes, Codex also tries the public DOI landing page or supplied article URL, including links to a paper PDF. Its default mode never attempts institutional access. When enabled, EZproxy is a fallback. The standalone CLI and DeepSeek Harness retain their existing institutional fallback unless `PAPER_FETCHER_OPEN_ACCESS_ONLY=1` is set. An arXiv ID or arXiv article link goes directly to arXiv and preserves the requested version.

If full text is unavailable, the result retains any metadata, abstract or preview already found. To look up additional metadata, call `get_paper_metadata` with your chosen provider.

## Features

- **MCP Server** - Integrate with Codex, DeepSeek Harness and Claude Code for AI-powered research
- **Multi-source search** - Search via Semantic Scholar or select Crossref in MCP
- **Full-text extraction** - Extract text from HTML and PDF sources
- **Publisher adapters** - Optimized extraction for Nature, ACS, Elsevier, Wiley, and more
- **Smart caching** - Cache fetched papers locally to avoid redundant requests
- **Rate limiting** - Built-in polite request delays
- **CLI interface** - Standalone command-line tool for batch operations

## Installation

```bash
# Clone the repository
git clone --branch codex/deepseek-harness https://github.com/te5555/paper-fetcher-ds.git
cd paper-fetcher-ds

# Install in development mode
pip install -e .
```

## Setup with Claude Code

Register paper-fetcher as an MCP server in Claude Code:

```bash
claude mcp add paper-fetcher -- paper-fetcher-mcp
```

After restarting Claude Code, you can ask Claude to search and fetch papers directly:

> "Search for recent papers on perovskite solar cells"
> "Fetch the full text of DOI 10.1038/s41566-024-01234-5"

## CLI Usage

### Login to EZproxy (institutional access)

```bash
# Opens a browser for manual login. Cookies are saved for future use.
paper-fetcher login

# Force re-login even if session appears valid
paper-fetcher login --force
```

### Search for papers

```bash
# Basic search
paper-fetcher search "organic photovoltaics stability"

# Limit results and filter by year
paper-fetcher search "perovskite solar cells" --limit 20 --year 2022-2025

# Search and fetch full texts
paper-fetcher search "silver nanowire transparent electrode" --fetch
```

### Fetch a single paper

```bash
# By DOI
paper-fetcher fetch "10.1038/s41566-024-01234-5"

# By URL
paper-fetcher fetch "https://www.nature.com/articles/s41566-024-01234-5"

# Fetch a specific arXiv version without a login or Unpaywall email
paper-fetcher fetch "arxiv:2301.08745v1" --format json > paper.json

# Output as markdown
paper-fetcher fetch "10.1038/s41566-024-01234-5" --format markdown
```

`fetch` writes the result to stdout and progress to stderr. With non-interactive stdin it skips prompts and uses any saved login. PDFs without a DOI use a digest of the article URL in the filename. `paper-fetcher cache clear` only removes recognized cache records whose filenames match their stored DOI.

### Batch fetch

```bash
# Create a file with one DOI per line
paper-fetcher batch dois.txt --format markdown --output ./papers
```

### Configuration

```bash
# View current config
paper-fetcher config-cmd

# Set email (required for Unpaywall OA detection)
paper-fetcher config-cmd --email your@email.com

# Set output directory
paper-fetcher config-cmd --output-dir ./my-papers
```

## Configuration

By default, the standalone CLI configuration is stored at `~/.paper-fetcher/config.json` and includes:

| Field | Description | Default |
|-------|-------------|---------|
| `proxy_base` | Your institution's EZproxy login URL | `https://eproxy.lib.hku.hk/login?url=` |
| `email` | Email for Unpaywall API (OA detection) | `""` (set via CLI) |
| `output_dir` | Directory for downloaded PDFs | `~/.paper-fetcher/papers` |
| `cache_dir` | Directory for cached results | `~/.paper-fetcher/cache` |
| `request_delay_min` | Minimum delay between requests (seconds) | `2.0` |
| `request_delay_max` | Maximum delay between requests (seconds) | `5.0` |

To use with a different institution's EZproxy, edit `~/.paper-fetcher/config.json`:

```json
{
  "proxy_base": "https://your-institution-proxy.edu/login?url=",
  "email": "your@email.com"
}
```

## MCP Tools

The first three MCP tools are available in every mode. NJU mode adds page lookup for approved local PDFs.

| Tool | Description |
|------|-------------|
| `search_papers` | Search for papers (query, limit, year_range, source) |
| `fetch_paper` | Fetch a paper by DOI, arXiv ID or URL (identifier, format) |
| `get_paper_metadata` | Get paper metadata without downloading full text (doi, source) |
| `read_imported_page` | NJU only. Read an approved PDF page (doi, page) |

Both metadata tools accept `source="crossref"` and show the publication type when supplied. Changes to the saved email take effect on the next fetch.

With `format="json"`, `fetch_paper` returns the paper fields plus `status`, `access_mode`, `access_issue`, `login_required` and `message`, even when login is required. The four possible statuses are `full_text`, `preview`, `metadata_only` and `unavailable`. The full-text check uses page structure and a minimum of 1,000 characters of body text. Short articles can be classified as previews, and pages without structural markers can still require manual verification.

## Project Structure

```
paper-fetcher/
├── paper_fetcher/
│   ├── mcp_server.py          # MCP server
│   ├── cli.py                 # CLI interface (Typer)
│   ├── fetcher.py             # Core fetching logic
│   ├── auth.py                # EZproxy authentication (Selenium)
│   ├── config.py              # Configuration management
│   ├── models.py              # Paper data model
│   ├── institutions/nju.py    # Verified OA and manual access instructions
│   ├── local_pdf.py           # Per-paper PDF check, approval and revocation
│   ├── sources/
│   │   ├── semantic_scholar.py
│   │   ├── public.py
│   │   ├── unpaywall.py
│   │   └── arxiv.py
│   └── extractors/
│       ├── html_extractor.py
│       ├── pdf_extractor.py
│       └── publisher_adapters/
│           ├── nature.py
│           ├── acs.py
│           ├── elsevier.py
│           ├── wiley.py
│           └── generic.py
├── scripts/setup_codex.py    # Project-local Codex setup
├── tests/
├── pyproject.toml
├── LICENSE
└── README.md
```

## Requirements

- Python >= 3.10
- Chrome browser (for EZproxy authentication)

## License

[MIT](LICENSE)

---

## 中文简介

**paper-fetcher** 是一个学术论文全文获取工具，可作为 Codex、DeepSeek Harness 和 Claude Code 的 MCP Server 使用，让 AI 直接帮你搜索和获取论文全文。

### 核心特性

- **三层获取策略**: Open Access (免费) → 机构代理 EZproxy (需登录) → 元数据兜底
- **MCP Server**: 注册到 Claude Code 后，直接用自然语言让 AI 搜论文、拉全文
- **多出版商适配**: 针对 Nature、ACS、Elsevier、Wiley 等做了专门的内容提取优化
- **本地缓存**: 已获取的论文自动缓存，避免重复请求
- **命令行工具**: 支持单篇获取、批量获取、搜索等操作

### Claude Code 快速开始

```bash
# 安装
pip install -e .

# 注册到 Claude Code
claude mcp add paper-fetcher -- paper-fetcher-mcp

# 设置邮箱 (Unpaywall OA 检测需要)
paper-fetcher config-cmd --email your@email.com

# 登录机构代理 (可选，用于获取付费论文)
paper-fetcher login
```

注册后重启 Claude Code，即可直接对话使用：

> "帮我搜几篇关于钙钛矿太阳能电池的最新论文"
> "把这篇 DOI 10.1038/xxx 的全文拉下来"

### 配置其他机构的 EZproxy

默认配置的是 HKU EZproxy。如需使用其他机构，编辑 `~/.paper-fetcher/config.json`：

```json
{
  "proxy_base": "https://your-proxy.university.edu/login?url="
}
```
