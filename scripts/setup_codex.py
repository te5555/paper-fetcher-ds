"""Register this checkout's paper-fetcher server with Codex for this project."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
CONFIG = ROOT / ".codex" / "config.toml"
DATA_ROOT = Path.home() / ".hku-paper-codex"
MODES = {
    "public": "public sources only",
    "nju": "public sources + NJU manual access",
    "hku": "public sources + HKU",
}


def server_env(institution):
    # Preserve the published public and HKU settings, including the shared data path.
    env = {
        "PAPER_FETCHER_CODEX": "1",
        "PAPER_FETCHER_HOME": str(DATA_ROOT / ("nju" if institution == "nju" else "data")),
        "PAPER_FETCHER_OPEN_ACCESS_ONLY": "0" if institution == "hku" else "1",
    }
    if institution == "nju":
        env["PAPER_FETCHER_INSTITUTION"] = "nju"
    return env


def codex_env(institution):
    env = os.environ.copy()
    env.pop("PAPER_FETCHER_DSH", None)
    env.pop("PAPER_FETCHER_INSTITUTION", None)
    env.update(server_env(institution))
    return env


def install(institution):
    if not PYTHON.is_file():
        # The shared macOS interpreter check must work before the editable install.
        sys.path.insert(0, str(ROOT))
        from deepseek_harness.install import venv_python

        subprocess.run([venv_python(), "-I", "-m", "venv", ROOT / ".venv"], check=True)
    subprocess.run([PYTHON, "-I", "-m", "pip", "install", "-e", ROOT], check=True)
    subprocess.run([PYTHON, "-I", ROOT / "deepseek_harness" / "check_mcp.py"],
                   env=codex_env(institution), check=True)


def server_block(institution):
    settings = "\n".join(
        f"{key} = {json.dumps(value, ensure_ascii=False)}"
        for key, value in server_env(institution).items()
    )
    return f"""# Managed by scripts/setup_codex.py
[mcp_servers.hkupapers]
command = {json.dumps(str(PYTHON), ensure_ascii=False)}
args = ["-I", "-m", "paper_fetcher.mcp_server"]
startup_timeout_sec = 30
tool_timeout_sec = 180

[mcp_servers.hkupapers.env]
{settings}
# End of hkupapers
"""


def update_config(original, institution):
    # Only replace an unedited block produced by this script.
    block = server_block(institution)
    for mode in MODES:
        previous = server_block(mode)
        if previous in original:
            updated = original.replace(previous, block, 1)
            break
    else:
        updated = original + ("\n\n" if original else "") + block

    conflict = f"Invalid TOML or conflicting hkupapers settings. Check {CONFIG}."
    if sys.version_info >= (3, 11):
        import tomllib

        try:
            servers = tomllib.loads(updated)["mcp_servers"]
            if servers["hkupapers"] != tomllib.loads(block)["mcp_servers"]["hkupapers"]:
                raise SystemExit(conflict)
        except (tomllib.TOMLDecodeError, KeyError, TypeError):
            raise SystemExit(conflict) from None
    elif "hkupapers" in updated.replace(block, "", 1):
        # Python 3.10 has no standard-library TOML parser.
        raise SystemExit(conflict)
    return updated


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--install", action="store_true", help="Install into .venv and verify MCP first")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--institution", choices=MODES, action="append",
                       help="Select public (default), NJU manual access or HKU EZproxy")
    group.add_argument("--enable-hku", dest="institution", action="append_const", const="hku",
                       help="Alias for --institution hku")
    parser.add_argument("--login", action="store_true", help="Log in manually with Chrome (HKU only)")
    args = parser.parse_args()
    if args.institution and len(args.institution) > 1:
        parser.error("Select only one institution.")
    institution = args.institution[0] if args.institution else "public"
    if args.login and institution != "hku":
        parser.error("--login requires --institution hku or --enable-hku.")
    if args.install:
        if sys.version_info < (3, 10):
            parser.error("Installation requires Python 3.10 or newer.")
        try:
            install(institution)
        except subprocess.CalledProcessError as exc:
            raise SystemExit(f"Installation or MCP check failed (exit {exc.returncode}).") from None
    elif not PYTHON.is_file():
        parser.error(f"Missing {PYTHON}. Run again with --install.")
    if CONFIG.resolve() != CONFIG or ROOT == Path.home().resolve():
        parser.error("Refusing to change linked or personal Codex settings.")

    original = CONFIG.read_bytes().decode("utf-8") if CONFIG.exists() else ""
    updated = update_config(original, institution)
    if args.login:
        try:
            subprocess.run([PYTHON, "-I", "-m", "paper_fetcher.cli", "login", "--force"],
                           env=codex_env(institution), check=True)
        except subprocess.CalledProcessError:
            raise SystemExit("HKU login failed. Codex settings were left unchanged.") from None
    if updated != original:
        CONFIG.parent.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=CONFIG.parent, delete=False) as tmp:
            tmp.write(updated.encode("utf-8"))
        os.replace(tmp.name, CONFIG)
    print(f"Configured hkupapers ({MODES[institution]}) in {CONFIG}")


if __name__ == "__main__":
    main()
