# FAQ / 常见问题

## 1. 没有 HKU 账号能用吗？

可以。按 [Codex 安装说明](README.md#codex--无账号快速开始) 从项目根目录运行 `python3 -I scripts/setup_codex.py --install`。默认只使用公开来源。只有你主动开启 HKU 后，工具才会在公开来源不足时尝试机构代理。

## 2. 怎么确认 Agent 读到了正文？

先用 `search_papers` 或 `get_paper_metadata` 确认候选论文，再用 `fetch_paper` 逐篇请求 `format="json"`。检查 `status`、`source`、`access_issue` 和 DOI。即使得到 `full_text`，也需要核对支持结论的原句和表格，尤其注意单位、样本和试验条件。摘要、预览和元数据都不足以证明某个具体实验结果。

## 3. 出版商要求登录、订阅或人机验证怎么办？

出版商可能拒绝访问、限制频率或仅返回摘要。工具无法保证取得全文。请查看 `access_issue`，例如 `access_denied`、`rate_limited` 或 `no_public_full_text`。遇到验证时请按出版商要求手动处理，也可以提供合法公开的论文链接。学校订阅不代表所有资源都可自动下载或发送给模型。

## 4. 搜索服务限流怎么办？

项目默认使用 Semantic Scholar 搜索。遇到限流可稍后再试，或将 `search_papers` 和 `get_paper_metadata` 的 `source` 参数设为 `"crossref"`。搜索服务能找到记录并不保证能获取正文。

## 5. EZproxy 会话过期怎么办？

已启用 HKU 时，MCP 会在检测到需要重新登录时返回 `login_required=true`。用与工具相同的配置目录重新登录，避免把会话保存到别的客户端。

- Codex 用户在项目根目录运行 `python3 -I scripts/setup_codex.py --enable-hku --login`。
- DeepSeek Harness 用户在 `deepseek_harness` 目录运行 `python install.py login`。
- 独立 CLI 用户运行 `paper-fetcher login --force`。

真实 HKU 会话仍待持有账号的用户验证。请勿分享 Cookie 或密码。

## 6. 支持其他学校吗？

南京大学请参阅 [NJU 使用指南](README.md#nju)，使用 `--institution nju`。需要订阅权限时由读者本人通过 CARSI 或 VPN 访问。NJU 模式无需填写 `proxy_base`。

`proxy_base` 可以配置为其他机构的 HTTPS EZproxy 登录地址。不同学校的域名改写、登录流程和资源订阅可能不同，需单独验证兼容性。

## 7. 需要安装什么环境？

需要 Python 3.10 或更新版本。Codex 安装脚本会创建项目虚拟环境并检查 MCP 工具。HKU 浏览器登录需要 Chrome。NJU 模式可使用学校支持的浏览器。
