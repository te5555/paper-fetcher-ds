"""Exercise the NJU access policy without any institution or publisher login."""

import asyncio
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from typer.testing import CliRunner

from paper_fetcher import Config, Paper, PaperFetcher, mcp_server
from paper_fetcher.cli import app
from paper_fetcher.sources import crossref, public, unpaywall
from paper_fetcher.sources.unpaywall import OAResult
from tests.test_public_mode import pdf, response

DOI = "10.1234/nju"
ARTICLE = "https://doi.org/" + DOI


class NjuTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stack = [
            patch.dict(os.environ, PAPER_FETCHER_INSTITUTION="nju", PAPER_FETCHER_HOME=tmp.name,
                       PAPER_FETCHER_OPEN_ACCESS_ONLY="0", PAPER_FETCHER_CODEX="1"),
            patch("paper_fetcher.config.DEFAULT_BASE_DIR", self.root),
            patch.object(mcp_server, "_fetcher", None),
            patch("paper_fetcher.fetcher.EZProxyAuth", side_effect=AssertionError("HKU accessed")),
            patch("requests.Session.send", side_effect=AssertionError("unexpected network request")),
        ]
        for mock in self.stack:
            mock.start()
            self.addCleanup(mock.stop)
        Config(request_delay_min=0, request_delay_max=0).save()
        self.runner = CliRunner()

    def fetch(self, identifier=DOI, fmt="json"):
        result = asyncio.run(mcp_server.fetch_paper(identifier, fmt))
        return json.loads(result) if fmt == "json" else result

    def test_nju_overrides_institutional_login_and_skips_cookie_directories(self):
        cfg = Config.load()
        self.assertEqual(cfg.institution, "nju")
        self.assertTrue(cfg.open_access_only)
        fetcher = PaperFetcher(cfg)
        self.assertFalse(Path(cfg.chrome_profile_dir).exists())
        with self.assertRaisesRegex(RuntimeError, "NJU"):
            _ = fetcher.auth
        result = self.runner.invoke(app, ["login"])
        self.assertNotEqual(result.exit_code, 0)
        self.assertIn("NJU", result.output)

    def test_closed_article_retains_metadata_and_offers_official_handoff(self):
        with patch.object(crossref, "check_oa", return_value=OAResult(title="Environmental study")):
            for identifier in (DOI, ARTICLE, "https://publisher.example/doi/" + DOI):
                item = self.fetch(identifier)
                self.assertEqual(item["status"], "metadata_only")
                self.assertEqual(item["title"], "Environmental study")
                self.assertEqual(item["access_mode"], "nju")
                self.assertEqual(item["access_issue"], "no_verified_open_access")
                self.assertFalse(item["login_required"])
                access = item["manual_access"]
                self.assertEqual(access["article_url"], ARTICLE)
                self.assertIn("lib.nju.edu.cn", access["carsi_url"])
                self.assertIn("nju.edu.cn", access["vpn_url"])
                self.assertIn("CARSI", item["message"])
                self.assertNotIn("HKU", item["message"])
            for fmt in ("markdown", "text"):
                result = self.fetch(DOI, fmt)
                self.assertIn(ARTICLE, result)
                self.assertIn("CARSI", result)

    def test_no_publisher_request_without_verified_oa_even_when_on_campus(self):
        with patch.object(crossref, "check_oa", side_effect=RuntimeError("outage")):
            result = self.fetch(DOI)
        self.assertEqual(result["access_issue"], "oa_lookup_failed")
        self.assertTrue(result["manual_access"])
        for identifier in ("https://journal.example/paper.pdf", "https://vpn.nju.edu.cn/login?token=secret"):
            result = self.fetch(identifier)
            self.assertEqual(result["access_issue"], "doi_required")
            self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(self.fetch("bad identifier")["access_issue"], "invalid_identifier")

    def test_closed_article_includes_crossref_abstract_and_no_login_url_query(self):
        with patch.object(crossref, "_get", return_value={
            "DOI": DOI, "title": ["A materials study"], "abstract": "<p>Short abstract</p>",
        }) as metadata:
            item = self.fetch(ARTICLE)
            self.assertEqual(item["status"], "metadata_only")
            self.assertEqual(item["abstract"], "Short abstract")
            private = self.fetch("https://vpn.nju.edu.cn/login?next=10.1234/a-secret")
            self.assertNotIn("a-secret", json.dumps(private))
            metadata.assert_called_once()

    def test_nju_ignores_unverified_public_cache_and_user_url(self):
        fetcher = PaperFetcher(Config.load())
        fetcher._save_cache(Paper(doi=DOI, source="open_access", full_text="Unverified. " * 160))
        article = public.Document(ARTICLE, pdf=pdf(DOI))
        oa = OAResult(is_oa=True, html_url=ARTICLE, title="Open access")
        with (
            patch.object(crossref, "check_oa", return_value=oa) as check,
            patch.object(public, "download", return_value=article) as download,
        ):
            data = self.fetch("https://unverified.example/" + DOI)
            self.assertEqual(data["status"], "full_text")
            self.assertEqual(data["oa_evidence"], "crossref")
            self.assertNotIn("Unverified", data["full_text"])
            self.assertFalse(data["manual_access"])
            self.assertEqual(download.call_args.args[0], ARTICLE)
            self.assertEqual(self.fetch(DOI)["full_text"], data["full_text"])
            check.assert_called_once()

    def test_unpaywall_location_used_when_configured(self):
        Config(email="user@example.org", request_delay_min=0, request_delay_max=0).save()
        url = "https://repository.example/oa.pdf"
        with (
            patch.object(unpaywall, "check_oa", return_value=OAResult(is_oa=True, pdf_url=url)),
            patch.object(public, "download", return_value=public.Document(url, pdf=pdf(DOI))),
        ):
            data = self.fetch(DOI)
        self.assertEqual(data["status"], "full_text")
        self.assertEqual(data["oa_evidence"], "unpaywall")

    def test_unpaywall_must_not_authorize_another_doi(self):
        Config(email="user@example.org").save()
        with (
            patch("requests.get") as get,
            patch.object(crossref, "check_oa", return_value=OAResult(title="Correct article")),
        ):
            get.return_value.json.return_value = {
                "doi": "10.1234/other", "is_oa": True,
                "best_oa_location": {"url_for_pdf": "https://repo.example/wrong.pdf"},
            }
            item = self.fetch()
        self.assertEqual(item["access_issue"], "no_verified_open_access")
        self.assertEqual(item["title"], "Correct article")

    def test_redirect_to_nju_gateway_is_blocked(self):
        with (
            patch.object(crossref, "check_oa", return_value=OAResult(is_oa=True, html_url=ARTICLE)),
            patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
            patch("requests.Session.send", side_effect=[
                response(ARTICLE, b"", status=302, location="https://authserver.nju.edu.cn/authserver/login"),
            ]) as send,
        ):
            item = self.fetch()
        self.assertEqual(item["access_issue"], "blocked_url")
        self.assertEqual(send.call_count, 1)
        self.assertFalse(item["login_required"])

    def test_local_check_approval_page_lookup_and_revocation(self):
        source = self.root / "private source.pdf"
        source.write_bytes(pdf(DOI))
        check = ["nju-import", str(source), "--doi", DOI]
        result = self.runner.invoke(app, check)
        self.assertEqual(result.exit_code, 0, result.exception)
        self.assertNotIn("cured for", result.output)
        with patch.object(crossref, "check_oa", return_value=OAResult()):
            self.assertFalse(self.fetch()["full_text"])
        result = self.runner.invoke(app, [*check, "--allow-mcp"])
        self.assertEqual(result.exit_code, 0, result.exception)
        data = self.fetch(ARTICLE)
        self.assertEqual(data["source"], "local_pdf")
        self.assertEqual(data["status"], "full_text")
        self.assertEqual(data["pdf_pages"], 1)
        self.assertLess(list(data).index("status"), list(data).index("full_text"))
        self.assertNotIn(str(source), json.dumps(data))
        self.assertIn("[PDF page 1]", data["full_text"])
        self.assertFalse(list((self.root / "cache").glob("*.json")))
        result = asyncio.run(mcp_server.read_imported_page(DOI, 1))
        self.assertIn("cured for 28 days", result)
        with self.assertRaises(ValueError):
            asyncio.run(mcp_server.read_imported_page(DOI, 2))
        result = self.runner.invoke(app, ["nju-forget", DOI])
        self.assertEqual(result.exit_code, 0, result.exception)
        self.assertTrue(source.is_file())
        with patch.object(crossref, "check_oa", return_value=OAResult()):
            self.assertFalse(self.fetch()["full_text"])
        with self.assertRaises(ValueError):
            asyncio.run(mcp_server.read_imported_page(DOI, 1))

    def test_no_local_access_in_other_profiles(self):
        source = self.root / "private source.pdf"
        source.write_bytes(pdf(DOI))
        result = self.runner.invoke(app, ["nju-import", str(source), "--doi", DOI, "--allow-mcp"])
        self.assertEqual(result.exit_code, 0, result.exception)
        with (
            patch.dict(os.environ, PAPER_FETCHER_INSTITUTION="public", PAPER_FETCHER_OPEN_ACCESS_ONLY="1"),
            patch.object(public, "download", side_effect=public.AccessError("access_denied")),
        ):
            self.assertFalse(self.fetch()["full_text"])
            with self.assertRaises(ValueError):
                asyncio.run(mcp_server.read_imported_page(DOI, 1))
