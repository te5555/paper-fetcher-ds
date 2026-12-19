# paper-fetcher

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

An MCP server and CLI tool for fetching academic paper full texts. Designed to work as a [Claude Code](https://docs.anthropic.com/en/docs/claude-code) MCP tool, enabling AI-assisted literature review and research workflows.

## How It Works

For a DOI, paper-fetcher checks the local cache, queries Unpaywall if an email is configured, then tries the publisher through EZproxy. An arXiv ID or arXiv article link goes directly to arXiv and preserves the requested version. A publisher link without a DOI uses EZproxy.

If full text is unavailable, the result retains any metadata, abstract or preview already found. To look up additional metadata, call `get_paper_metadata` with your chosen provider.

## Features

- **MCP Server** - Integrate directly with Claude Code for AI-powered research
- **Multi-source search** - Search via Semantic Scholar or select Crossref in MCP
- **Full-text extraction** - Extract text from HTML and PDF sources
- **Publisher adapters** - Optimized extraction for Nature, ACS, Elsevier, Wiley, and more
- **Smart caching** - Cache fetched papers locally to avoid redundant requests
- **Rate limiting** - Built-in polite request delays
- **CLI interface** - Standalone command-line tool for batch operations

## Installation

```bash
# Clone the repository
git clone https://github.com/te5555/paper-fetcher-ds.git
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

Configuration is stored at `~/.paper-fetcher/config.json` and includes:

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
  "proxy_base": "http://your-institution-proxy.edu/login?url=",
  "email": "your@email.com"
}
```

## MCP Tools

When used as an MCP server, paper-fetcher exposes three tools:

| Tool | Description |
|------|-------------|
| `search_papers` | Search for papers (query, limit, year_range, source) |
| `fetch_paper` | Fetch a paper by DOI, arXiv ID or URL (identifier, format) |
| `get_paper_metadata` | Get paper metadata without downloading full text (doi, source) |

Both metadata tools accept `source="crossref"` and show the publication type when supplied. Changes to the saved email take effect on the next fetch.

With `format="json"`, `fetch_paper` returns the paper fields plus `status`, `login_required` and `message`, even when login is required. The four possible statuses are `full_text`, `preview`, `metadata_only` and `unavailable`. The full-text check uses page structure and a minimum of 1,000 characters of body text. Short articles can be classified as previews, and pages without structural markers can still require manual verification.

## Project Structure

```
paper-fetcher/
├── paper_fetcher/
│   ├── mcp_server.py          # MCP server (3 tools)
│   ├── cli.py                 # CLI interface (Typer)
│   ├── fetcher.py             # Core fetching logic
│   ├── auth.py                # EZproxy authentication (Selenium)
│   ├── config.py              # Configuration management
│   ├── models.py              # Paper data model
│   ├── sources/
│   │   ├── semantic_scholar.py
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

**paper-fetcher** 是一个学术论文全文获取工具，可作为 Claude Code 的 MCP Server 使用，让 AI 直接帮你搜索和获取论文全文。

### 核心特性

- **三层获取策略**: Open Access (免费) → 机构代理 EZproxy (需登录) → 元数据兜底
- **MCP Server**: 注册到 Claude Code 后，直接用自然语言让 AI 搜论文、拉全文
- **多出版商适配**: 针对 Nature、ACS、Elsevier、Wiley 等做了专门的内容提取优化
- **本地缓存**: 已获取的论文自动缓存，避免重复请求
- **命令行工具**: 支持单篇获取、批量获取、搜索等操作

### 快速开始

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
  "proxy_base": "http://your-proxy.university.edu/login?url="
}
```
