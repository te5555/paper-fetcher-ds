"""Offline regression checks for the DeepSeek Harness integration."""

import asyncio
import json
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from deepseek_harness import install
from paper_fetcher import mcp_server
from paper_fetcher.auth import EZProxyAuth
from paper_fetcher.config import Config
from paper_fetcher.models import Paper
from paper_fetcher.sources import crossref, semantic_scholar, unpaywall


class DeepSeekTests(unittest.TestCase):
    def test_macos_installer_can_bootstrap_with_working_python(self):
        working = sys.executable
        with (
            patch.object(install.sys, "platform", "darwin"),
            patch.object(install.sys, "executable", "/unusable/python3"),
            patch.dict(sys.modules, {"pyexpat": None}),
            patch.object(install.shutil, "which", return_value=working),
        ):
            self.assertEqual(install.venv_python(), working)

    def test_bundle_uses_installed_interpreter_and_private_data(self):
        with tempfile.TemporaryDirectory(prefix="hku test ") as tmp:
            root = Path(tmp)
            bundle = root / "bundle"
            python = root / "python"
            python.touch()
            with (
                patch.multiple(install, ROOT=root, BUNDLE=bundle, PYTHON=python),
                patch.object(install, "run"),
                patch("builtins.print"),
            ):
                install.install()
            manifest = json.loads((bundle / "package.json").read_text(encoding="utf-8"))
            path = bundle / manifest["dsh"]["bundle"]["patch"]
            text = path.read_text(encoding="utf-8")
            self.assertIn("@deepseek-ai/dsh-mcp-client", text)
            self.assertIn("transport: stdio", text)
            self.assertIn(json.dumps(str(python), ensure_ascii=False), text)
            self.assertIn(json.dumps(str(root / "data"), ensure_ascii=False), text)
            self.assertNotIn("cookies.json", text)

    def test_default_search_stays_on_semantic_scholar(self):
        with (
            patch.object(semantic_scholar, "search", return_value=[]) as search,
            patch.object(crossref, "search") as other,
        ):
            asyncio.run(mcp_server.search_papers("test"))
            search.assert_called_once()
            other.assert_not_called()

    def test_crossref_dates_and_metadata(self):
        item = {
            "DOI": "10.1000/demo",
            "title": ["Study"],
            "author": [{"name": "Team"}],
            "published": {"date-parts": [[2022]]},
            "abstract": "<jats:p>Summary</jats:p>",
        }
        with patch.object(crossref, "_get", return_value={"items": [item]}) as request:
            answer = asyncio.run(
                mcp_server.search_papers("test", 2, "2020-2023", "crossref")
            )
            self.assertIn("10.1000/demo", answer)
            self.assertEqual(
                request.call_args.args[1]["filter"],
                "from-pub-date:2020,until-pub-date:2023",
            )
        with patch.object(crossref, "_get", return_value=item):
            record = asyncio.run(mcp_server.get_paper_metadata(item["DOI"], "crossref"))
            self.assertIn("Summary", record)
            self.assertNotIn("jats", record)
        with self.assertRaises(ValueError):
            crossref.search("test", year_range="2023-2020")

    def test_limits_do_not_look_like_empty_results(self):
        with (
            patch.object(
                semantic_scholar.requests, "get", return_value=Mock(status_code=429)
            ),
            patch.object(semantic_scholar.time, "sleep"),
        ):
            with self.assertRaisesRegex(RuntimeError, "rate limit"):
                semantic_scholar.search("test")

    def test_expired_session_instructions(self):
        fetcher = Mock()
        fetcher.fetch.return_value = Paper(title="Test", abstract="Summary")
        fetcher._auth.session_expired = True
        with patch.object(mcp_server, "_get_fetcher", return_value=fetcher):
            reply = asyncio.run(mcp_server.fetch_paper("10.1000/demo"))
        self.assertIn("login", reply)
        self.assertIn("Only metadata", reply)

    def test_no_unpaywall_request_without_email(self):
        with patch.object(unpaywall.requests, "get") as get:
            self.assertFalse(unpaywall.check_oa("10.1000/demo", email="").is_oa)
            get.assert_not_called()

    def test_login_page_is_not_proof_of_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Config(
                output_dir=tmp,
                cache_dir=tmp,
                chrome_profile_dir=tmp,
                cookie_path=str(Path(tmp) / "cookies.json"),
            )
            auth = EZProxyAuth(config)
            response = Mock(
                url="https://login.example.org/?next=eproxy.lib.hku.hk", ok=True
            )
            auth._session = Mock()
            auth._session.get.return_value = response
            self.assertFalse(auth._validate_session())
            response.url = "https://www-nature-com.eproxy.lib.hku.hk/"
            self.assertTrue(auth._validate_session())

    def test_proxy_host_must_match_configured_domain(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Config(
                proxy_base="https://library.example.org/login?url=",
                output_dir=tmp,
                cache_dir=tmp,
                chrome_profile_dir=tmp,
                cookie_path=str(Path(tmp) / "cookies.json"),
            )
            auth = EZProxyAuth(cfg)
            proxy_url = "https://journal.library.example.org/article"
            self.assertEqual(auth.get_proxied_url(proxy_url), proxy_url)
            other = "https://example.com/?redirect=library.example.org"
            self.assertEqual(auth.get_proxied_url(other), cfg.proxy_base + other)
