"""Exercise the project-local Codex installer in a disposable checkout."""

import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from deepseek_harness import install


class CodexSetupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="paper setup ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "project"
        self.script = self.root / "scripts" / "setup_codex.py"
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(Path(__file__).resolve().parents[1] / "scripts" / self.script.name, self.script)
        self.config = self.root / ".codex" / "config.toml"
        self.python = self.root / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        self.python.parent.mkdir(parents=True)
        self.python.touch()

    def run_setup(self, *args):
        return subprocess.run(
            [sys.executable, "-I", self.script, *args], cwd=self.home,
            env=dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home)),
            capture_output=True, text=True,
        )

    @unittest.skipUnless(sys.version_info >= (3, 11), "requires stdlib TOML reader")
    def test_project_defaults_and_explicit_hku_switch(self):
        import tomllib

        for args, expected in [((), "1"), (("--enable-hku",), "0"), ((), "1")]:
            result = self.run_setup(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(self.config.is_file())
            settings = tomllib.loads(self.config.read_text(encoding="utf-8"))
            server = settings["mcp_servers"]["hkupapers"]
            self.assertEqual(server["command"], str(self.python))
            self.assertEqual(server["args"], ["-I", "-m", "paper_fetcher.mcp_server"])
            self.assertEqual(server["startup_timeout_sec"], 30)
            self.assertEqual(server["tool_timeout_sec"], 180)
            self.assertEqual(server["env"]["PAPER_FETCHER_OPEN_ACCESS_ONLY"], expected)
            self.assertEqual(server["env"]["PAPER_FETCHER_CODEX"], "1")
            self.assertEqual(server["env"]["PAPER_FETCHER_HOME"], str(self.home / ".hku-paper-codex/data"))
        self.assertFalse((self.home / ".codex").exists())

    def test_switch_nju_and_restore_published_settings(self):
        self.config.parent.mkdir()
        prefix = '[mcp_servers.other]\ncommand = "custom"\n\n'
        legacy = prefix + f"""# Managed by scripts/setup_codex.py
[mcp_servers.hkupapers]
command = {json.dumps(str(self.python), ensure_ascii=False)}
args = ["-I", "-m", "paper_fetcher.mcp_server"]
startup_timeout_sec = 30
tool_timeout_sec = 180

[mcp_servers.hkupapers.env]
PAPER_FETCHER_CODEX = "1"
PAPER_FETCHER_HOME = {json.dumps(str(self.home / ".hku-paper-codex/data"), ensure_ascii=False)}
PAPER_FETCHER_OPEN_ACCESS_ONLY = "1"
# End of hkupapers
"""
        self.config.write_bytes(legacy.encode("utf-8"))
        for mode in ("public", "hku"):
            result = self.run_setup("--institution", "nju")
            self.assertEqual(result.returncode, 0, result.stderr)
            current = self.config.read_text(encoding="utf-8")
            self.assertTrue(current.startswith(prefix))
            self.assertEqual(current.count("[mcp_servers.hkupapers]"), 1)
            self.assertIn('PAPER_FETCHER_INSTITUTION = "nju"', current)
            self.assertIn('PAPER_FETCHER_OPEN_ACCESS_ONLY = "1"', current)
            nju = json.dumps(str(self.home / ".hku-paper-codex/nju"), ensure_ascii=False)
            self.assertIn(f"PAPER_FETCHER_HOME = {nju}", current)
            self.assertEqual(self.run_setup("--institution", "nju").returncode, 0)
            self.assertEqual(self.config.read_bytes(), current.encode("utf-8"))
            result = self.run_setup("--institution", mode)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = legacy if mode == "public" else legacy.replace(
                'PAPER_FETCHER_OPEN_ACCESS_ONLY = "1"', 'PAPER_FETCHER_OPEN_ACCESS_ONLY = "0"'
            )
            self.assertEqual(self.config.read_bytes(), expected.encode("utf-8"))
        self.assertEqual(self.run_setup("--institution", "nju").returncode, 0)
        self.assertEqual(self.run_setup().returncode, 0)
        self.assertEqual(self.config.read_bytes(), legacy.encode("utf-8"))

    def test_nju_installer_checks_mcp_with_isolated_environment(self):
        with (
            patch.object(sys, "argv", [str(self.script), "--install", "--institution", "nju"]),
            patch.dict(os.environ, PAPER_FETCHER_DSH="1", PAPER_FETCHER_OPEN_ACCESS_ONLY="0"),
            patch.object(Path, "home", return_value=self.home),
            patch.object(subprocess, "run") as launch,
        ):
            runpy.run_path(str(self.script), run_name="__main__")
        self.assertEqual(launch.call_count, 2)
        self.assertEqual(Path(launch.call_args.args[0][-1]).name, "check_mcp.py")
        env = launch.call_args.kwargs["env"]
        self.assertEqual(env["PAPER_FETCHER_HOME"], str(self.home / ".hku-paper-codex/nju"))
        self.assertEqual(env["PAPER_FETCHER_INSTITUTION"], "nju")
        self.assertEqual(env["PAPER_FETCHER_CODEX"], "1")
        self.assertEqual(env["PAPER_FETCHER_OPEN_ACCESS_ONLY"], "1")
        self.assertNotIn("PAPER_FETCHER_DSH", env)

    def test_incompatible_institution_flags_fail_before_install_or_login(self):
        for mode in ("nju", "public"):
            for flags in (["--enable-hku"], ["--login"], ["--institution", "hku", "--login"]):
                with (
                    self.subTest(mode=mode, flags=flags),
                    patch.object(sys, "argv", [str(self.script), "--install", "--institution", mode, *flags]),
                    patch.object(subprocess, "run") as launch,
                    patch.object(sys, "stderr"),
                ):
                    with self.assertRaises(SystemExit) as error:
                        runpy.run_path(str(self.script), run_name="__main__")
                    self.assertEqual(error.exception.code, 2)
                    launch.assert_not_called()
                    self.assertFalse(self.config.exists())

    def test_failed_hku_login_preserves_nju_settings(self):
        self.assertEqual(self.run_setup("--institution", "nju").returncode, 0)
        original = self.config.read_bytes()
        with (
            patch.object(sys, "argv", [str(self.script), "--institution", "hku", "--login"]),
            patch.dict(os.environ, PAPER_FETCHER_INSTITUTION="nju"),
            patch.object(Path, "home", return_value=self.home),
            patch.object(subprocess, "run", side_effect=subprocess.CalledProcessError(1, "login")) as login,
        ):
            with self.assertRaisesRegex(SystemExit, "HKU login failed"):
                runpy.run_path(str(self.script), run_name="__main__")
        self.assertNotIn("PAPER_FETCHER_INSTITUTION", login.call_args.kwargs["env"])
        self.assertEqual(self.config.read_bytes(), original)

    def test_manual_login_requires_opt_in_and_uses_codex_home(self):
        self.assertNotEqual(self.run_setup("--login").returncode, 0)
        self.assertFalse(self.config.exists())
        with (
            patch.object(sys, "argv", [str(self.script), "--enable-hku", "--login"]),
            patch.object(Path, "home", return_value=self.home),
            patch.object(subprocess, "run") as launch,
        ):
            runpy.run_path(str(self.script), run_name="__main__")
        launch.assert_called_once()
        self.assertEqual(list(map(str, launch.call_args.args[0])),
                         [str(self.python), "-I", "-m", "paper_fetcher.cli", "login", "--force"])
        env = launch.call_args.kwargs["env"]
        self.assertEqual(env["PAPER_FETCHER_HOME"], str(self.home / ".hku-paper-codex/data"))
        self.assertEqual(env["PAPER_FETCHER_OPEN_ACCESS_ONLY"], "0")

    def test_preserves_other_project_settings_and_is_idempotent(self):
        self.config.parent.mkdir()
        original = b'# local settings\r\n[mcp_servers.other]\r\ncommand = "custom"'
        self.config.write_bytes(original)
        self.assertEqual(self.run_setup().returncode, 0)
        updated = self.config.read_bytes()
        self.assertTrue(updated.startswith(original))
        self.assertNotEqual(original, updated)
        self.assertEqual(self.run_setup().returncode, 0)
        self.assertEqual(self.config.read_bytes(), updated)

    def test_conflicting_manual_server_is_not_overwritten(self):
        self.config.parent.mkdir()
        original = b'[mcp_servers."hkupapers"]\ncommand = "custom"\n'
        self.config.write_bytes(original)
        self.assertNotEqual(self.run_setup().returncode, 0)
        self.assertEqual(self.config.read_bytes(), original)

    def test_missing_venv_leaves_no_config(self):
        self.python.unlink()
        self.assertNotEqual(self.run_setup().returncode, 0)
        self.assertFalse(self.config.exists())

    def test_install_creates_venv_and_only_registers_after_mcp_check(self):
        self.python.unlink()
        (self.root / "pyproject.toml").touch()
        checker = self.root / "deepseek_harness" / "check_mcp.py"
        checker.parent.mkdir()
        checker.touch()
        commands = []

        def launch(args, *, check, env=None):
            cmd = list(map(str, args))
            commands.append(cmd)
            self.assertTrue(check)
            self.assertFalse(self.config.exists())
            if "venv" in cmd:
                self.python.touch()
            if str(checker) in cmd:
                self.assertEqual(env["PAPER_FETCHER_OPEN_ACCESS_ONLY"], "1")
                self.assertEqual(env["PAPER_FETCHER_HOME"], str(self.home / ".hku-paper-codex/data"))
                if len(commands) == 3:
                    raise subprocess.CalledProcessError(1, cmd)

        with (
            patch.object(sys, "argv", [str(self.script), "--install"]),
            patch.object(sys, "path", sys.path.copy()),
            patch.object(Path, "home", return_value=self.home),
            patch.object(install, "venv_python", return_value="working-python"),
            patch.object(subprocess, "run", side_effect=launch),
        ):
            with self.assertRaises(SystemExit):
                runpy.run_path(str(self.script), run_name="__main__")
            self.assertFalse(self.config.exists())
            pip = [str(self.python), "-I", "-m", "pip", "install", "-e", str(self.root)]
            verify = [str(self.python), "-I", str(checker)]
            self.assertEqual(commands, [
                ["working-python", "-I", "-m", "venv", str(self.root / ".venv")],
                pip, verify,
            ])
            runpy.run_path(str(self.script), run_name="__main__")
            self.assertEqual(commands[3:], [pip, verify])
            self.assertTrue(self.config.is_file())

    @unittest.skipIf(os.name == "nt", "creating Windows symlinks requires extra privileges")
    def test_symlink_to_personal_settings_is_not_followed(self):
        personal = self.home / ".codex"
        personal.mkdir()
        self.config.parent.symlink_to(personal, target_is_directory=True)
        self.assertNotEqual(self.run_setup().returncode, 0)
        self.assertFalse((personal / "config.toml").exists())
