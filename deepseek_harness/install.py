"""Local installer for the HKU paper-fetcher DeepSeek Harness bundle."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path.home() / ".hku-paper-dsh"
ENV = ROOT / "venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
BUNDLE = ROOT / "bundle"
SOURCE = Path(__file__).resolve().parents[1]
SERVER = "hkupapers"
ARGS = ["-I", "-m", "paper_fetcher.mcp_server"]


def run(*args):
    subprocess.run(list(map(str, args)), check=True)


def venv_python():
    """A mismatched macOS libexpat can prevent pip from starting."""
    if sys.platform != "darwin":
        return sys.executable
    try:
        import pyexpat
        return sys.executable
    except ImportError:
        for name in ("python3.13", "python3.12", "python3.11", "python3.10"):
            python = shutil.which(name)
            if python and subprocess.run(
                [python, "-I", "-c", "import pyexpat, venv, ensurepip"],
                capture_output=True,
            ).returncode == 0:
                print(f"当前 Python 无法加载 pyexpat，改用 {python} 创建环境。")
                return python
        raise SystemExit("当前 Python 无法加载 pyexpat。请使用正常的 Python 3.10+ 重新安装。")


def install():
    if not (SOURCE / "pyproject.toml").is_file():
        raise SystemExit("请完整解压压缩包后再运行安装脚本。")
    ROOT.mkdir(mode=0o700, exist_ok=True)
    if not PYTHON.exists():
        # Use the platform defaults (symlinks on POSIX), including for Python shims.
        run(venv_python(), "-I", "-m", "venv", ENV)
    # Build in a temporary copy so the distribution directory stays read-only.
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "source"
        src.mkdir()
        for name in ("pyproject.toml", "LICENSE"):
            shutil.copyfile(SOURCE / name, src / name)
        for py in (SOURCE / "paper_fetcher").rglob("*.py"):
            target = src / py.relative_to(SOURCE)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(py, target)
        run(
            PYTHON,
            "-I",
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            str(src),
        )
    check()
    BUNDLE.mkdir(exist_ok=True)
    manifest = {
        "name": "dsh-hku-papers",
        "version": "1.0.0",
        "private": True,
        "description": "HKU Papers · Semantic Scholar 文献检索与 HKU EZproxy 单篇全文",
        "files": ["cordis.patch.yml"],
        "dsh": {"bundle": {"patch": "./cordis.patch.yml"}},
    }
    (BUNDLE / "package.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    patch = f"""- insert:
    - id: mcp-hku-papers
      name: '@deepseek-ai/dsh-mcp-client'
      config:
        serverName: {SERVER}
        transport: stdio
        command: {json.dumps(str(PYTHON), ensure_ascii=False)}
        args: {json.dumps(ARGS)}
        startupTimeoutMs: 60000
        toolCallTimeoutMs: 180000
        env:
          PAPER_FETCHER_HOME: {json.dumps(str(ROOT / "data"), ensure_ascii=False)}
          PAPER_FETCHER_DSH: "1"
"""
    (BUNDLE / "cordis.patch.yml").write_text(patch, encoding="utf-8")
    print(
        "\n本机 MCP 自检通过。将下面这段话复制到本机 DeepSeek Harness 的创造模式中。\n"
    )
    print(
        f"请用 plugin_manager 的 install_bundle 在当前 profile 安装并启用本地组合包「{BUNDLE}」。"
        "先查看 package.json 和 cordis.patch.yml。只添加这个包，保留其他设置。"
        "确认 hkupapers 的 search_papers、get_paper_metadata、fetch_paper 三个工具可见。"
        "如果需要重启请提示我。不要读取 Cookie 或下载任何论文。"
    )
    print(
        f"\n也可在 MCP 设置中手动添加一项，二选一。\n名称 {SERVER}\n传输 stdio\n命令 {PYTHON}\n参数 {json.dumps(ARGS)}\n环境变量 PAPER_FETCHER_HOME={ROOT / 'data'}\n环境变量 PAPER_FETCHER_DSH=1\n"
    )


def check():
    if not PYTHON.exists():
        raise SystemExit("请先运行安装脚本，不带参数。")
    run(PYTHON, "-I", Path(__file__).resolve().with_name("check_mcp.py"))


def main():
    if sys.version_info < (3, 10):
        raise SystemExit("需要 Python 3.10 或更高版本。")
    if os.name == "posix":
        os.umask(0o077)
    os.environ["PAPER_FETCHER_HOME"] = str(ROOT / "data")
    os.environ["PAPER_FETCHER_DSH"] = "1"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        nargs="?",
        choices=["install", "check", "login", "email"],
        default="install",
    )
    action = parser.parse_args().action
    if action == "install":
        install()
    elif action == "check":
        check()
    else:
        if not PYTHON.exists():
            raise SystemExit("请先运行安装脚本，不带参数。")
        if action == "login":
            run(PYTHON, "-I", "-m", "paper_fetcher.cli", "login", "--force")
        else:
            email = input("请输入用于 Unpaywall 的联系邮箱，留空取消 > ").strip()
            if email:
                if "@" not in email or any(c in email for c in " &?#"):
                    raise SystemExit("请检查邮箱格式。")
                run(
                    PYTHON,
                    "-I",
                    "-m",
                    "paper_fetcher.cli",
                    "config-cmd",
                    "--email",
                    email,
                )


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        raise SystemExit(
            f"操作失败，退出码 {exc.returncode}。请查看上方错误和 README.md。"
        )
