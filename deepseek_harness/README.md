# HKU Papers · DeepSeek Harness 本地适配包

用 DeepSeek Harness 搜外文论文、核对 DOI，并按需尝试获取单篇全文。基于 [fermionoid/paper-fetcher](https://github.com/fermionoid/paper-fetcher/tree/e22f9f1565c5bfa865ac24a27e645b5607aae49a) 的独立适配版。保留 MIT 许可，见 [LICENSE](../LICENSE)。无须 Claude Code、Git 或另外提供模型 API Key。请在运行 Harness 的同一台电脑、同一用户下安装。需要已配置模型的本地 DeepSeek Harness、Python 3.10 以上版本（推荐 3.12）、pip 和 venv。依赖包需联网下载。使用港大登录还需 Chrome。

## 1　安装和自检

在仓库根目录执行 `cd deepseek_harness`，后续命令均在该目录执行。根据系统运行其中一条命令。

| 操作 | Windows PowerShell | macOS / Linux |
|---|---|---|
| 安装 | `py -3 install.py` | `python3 install.py` |
| 再次自检 | `py -3 install.py check` | `python3 install.py check` |
| 可选，配置 Unpaywall 邮箱 | `py -3 install.py email` | `python3 install.py email` |
| 按需登录或续期 HKU | `py -3 install.py login` | `python3 install.py login` |

安装脚本会在用户主目录的 `~/.hku-paper-dsh/` 创建独立虚拟环境，通过本地 stdio 检查工具签名，然后生成 `bundle/` 组合包。它不会写入 Harness 的 profile。Windows 没有 py 启动器时可用 python 替换 py -3。首次安装请留出约 1 GB 空间。

macOS 上如果当前 Python 无法加载 `pyexpat`，首次安装会在本机查找可用的 Python 3.13 至 3.10，并显示选用的路径。若之前安装中断，虚拟环境已损坏，可先关闭服务并将 `~/.hku-paper-dsh/venv` 改名备份，再重新安装。请保留 `data` 目录。

## 2　接入 DeepSeek Harness

推荐把安装脚本打印的整段中文安装请求复制到**本机 DeepSeek Harness 的创造模式**。它包含本机组合包的绝对路径。检查将要添加的配置后，按界面提示确认。若出现 restart-required，请重启 Harness 后新开会话。组合包仅插入一行官方 @deepseek-ai/dsh-mcp-client 配置，作用于当前 profile 下的会话。

也可只用以下一种方式完成接入，避免重复注册。

- **设置界面**　若当前版本有 MCP 设置，新增 stdio 服务，名称填 hkupapers，命令填脚本打印的 Python 可执行文件完整路径。按顺序填三个单独参数 `-I`、`-m`、`paper_fetcher.mcp_server`。添加安装脚本显示的两个环境变量 `PAPER_FETCHER_HOME` 和 `PAPER_FETCHER_DSH`，以便服务复用专属登录目录。若界面要求 JSON 数组，填 `["-I","-m","paper_fetcher.mcp_server"]`。工具调用超时建议 180 秒。
- **dsh 命令行**　使用现有 profile 的实际名称替换 PROFILE。macOS / Linux 可执行 `dsh plugin --profile PROFILE add "$HOME/.hku-paper-dsh/bundle"`，PowerShell 可执行 `dsh plugin --profile PROFILE add "$HOME\.hku-paper-dsh\bundle"`。重启相应 profile。

## 3　先检索，再按需登录

可直接发送给 Harness 的三个示例

> 调用 hkupapers 的 search_papers，用 source="crossref" 搜 urban green space and mental health，year_range="2021-2025"，limit=5。按标题、作者、年份、来源和 DOI 整理。请区分期刊、书籍和会议论文，只列题录。

> 选取上面第一篇的 DOI，用 get_paper_metadata 和相同的 source 核对作者、年份、摘要。缺失的摘要明确标出。

> 仅用 fetch_paper 尝试获取我指定的这一篇 DOI。区分全文、预览、仅题录或摘要、无法获取。若需登录就停下提醒我，不要读取或输出登录信息。

`fetch_paper` 支持 DOI、论文网址及带版本号的 arXiv 编号。直接查询 arXiv 无需登录或填写邮箱。修改邮箱后，下次获取论文时即生效。Crossref 检索和回查会显示数据源提供的文献类型。

使用 `format="json"` 时，可从 `status` 读取 `full_text`、`preview`、`metadata_only` 或 `unavailable`。需要登录时，`login_required` 为真，`message` 给出登录提示，已有摘要仍会保留。全文判断依赖网页结构及至少 1,000 个正文字符，短文和没有明确标记的预览页仍需人工核对。

检索和题录查询默认使用 Semantic Scholar。遇到 429 限流可稍后重试，或明确指定 source="crossref"。两个数据库的覆盖范围、摘要和引用计数不同，Crossref 来源字段也可能是书名或会议录。检索词与 DOI 会发往所选数据服务。无自动跨库转发。此包没有直连 Find@HKUL、Scopus 或 Web of Science 的专用检索接口。

获取全文前，如需开放获取查找，可执行 email 命令，联系邮箱会随 DOI 提交给 Unpaywall。未配置时跳过该查询。需要学校订阅时执行 login 命令，脚本首次可能下载浏览器驱动。请仅在打开的浏览器中完成港大认证及验证。登录检测使用经 HKU 代理访问的 Nature 页面。若失败，请先通过 [HKUL 访问指南](https://libguides.lib.hku.hk/e-resources/home) 确认个人权限和浏览器访问情况。重新登录后如仍报过期，重启 MCP 服务。登录成功不保证每篇均有订阅或能提取正文。

## 4　数据与权限

- 登录会话、下载及缓存独立保存在 `~/.hku-paper-dsh/data/`。Cookie 是敏感文件，请勿上传、分享或提交。不要把密码、验证码或 Cookie 发给模型。仅在本机可信环境运行。
- fetch_paper 会将提取的内容作为工具结果交给 Harness，可能进入会话记录及所用云模型。请先确认授权和数据使用要求。如仅需文献发现，只调用检索和题录工具。遵守 [HKUL 电子资源使用规定](https://lib.hku.hk/general/warning.html)，避免系统性抓取与连续批量下载。
- 卸载时先在 Harness 插件页移除 dsh-hku-papers，或在设置里移除手动添加的 hkupapers 服务。关闭服务，备份需保留的论文后再按需清理主目录下的 .hku-paper-dsh 文件夹。若要注销登录，请另在学校网站退出。
- 安装失败时先检查 Python 版本、pip、venv 及 PyPI 连接。自检通过但工具未出现时确认已经把组合包装到正在使用的 profile，且未重复配置同名服务。远程运行的 Web 服务无法直接启动个人电脑上的 Python。

## 适配及验证范围

本版增加本地安装、自检、DeepSeek Harness 组合包生成、独立数据目录及 Crossref 可选检索。HKU 入口设为 HTTPS，登录仅在代理子域保存匹配的 Cookie。保留原项目三个 MCP 工具名。依赖版本见 [pyproject.toml](../pyproject.toml)。安装脚本在临时目录构建，生成的配置不会包含账号或密钥。

Linux、Python 3.12 下曾使用官方 @deepseek-ai/dsh-mcp-client 0.3.0-rc.4 和 Cordis 测试环境验证组合包。macOS、Python 3.13 下已验证本地安装、stdio 工具发现、Crossref 在线检索与 DOI 回查，以及未登录时的 JSON 响应。测试未覆盖桌面端安装界面、真实 HKU 登录或付费全文获取。

[DeepSeek Harness 配置组合包](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/develop/basic/publish.zh.md) · [MCP 客户端](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/mcp/mcp-client/README.zh.md)
