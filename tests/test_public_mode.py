"""Exercise the same anonymous fetch path used by the Codex MCP server."""

import asyncio
import json
import os
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import pymupdf
import requests

from paper_fetcher import Config, Paper, PaperFetcher, mcp_server


def response(url, content, mime="text/html", status=200, location=None):
    result = requests.Response()
    result.url = url
    result.status_code = status
    result.headers["content-type"] = mime
    result.raw = BytesIO(content)
    if location:
        result.headers["location"] = location
    return result


def pdf(doi):
    with pymupdf.open() as doc:
        page = doc.new_page()
        page.insert_text((40, 40), f"Concrete mix design\nhttps://doi.org/{doi}\n"
                         + "Samples were cured for 28 days under identical conditions.\n" * 32)
        return doc.tobytes()


class PublicModeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for mock in (
            patch("paper_fetcher.config.DEFAULT_BASE_DIR", self.root),
            patch.dict(os.environ, PAPER_FETCHER_OPEN_ACCESS_ONLY="1"),
            patch("paper_fetcher.fetcher.EZProxyAuth",
                  side_effect=AssertionError("public mode must never start EZproxy")),
            patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 443))]),
            patch.object(mcp_server, "_fetcher", None),
        ):
            mock.start()
            self.addCleanup(mock.stop)
        cfg = Config(request_delay_min=0, request_delay_max=0)
        cfg.save()
        self.fetcher = PaperFetcher(Config.load(), interactive=False)

    def call(self, identifier):
        return json.loads(asyncio.run(mcp_server.fetch_paper(identifier, "json")))

    def test_public_doi_follows_article_link_and_preserves_pdf(self):
        doi = "10.1234/mix"
        article = "https://journal.example/vol/1"
        data = pdf(doi)
        replies = {
            "https://doi.org/" + doi: response("https://doi.org/" + doi, b"", status=302, location=article),
            article: response(article, b'<h1>Concrete</h1><meta name="citation_pdf_url" content="paper.pdf">'),
            "https://journal.example/vol/paper.pdf": response(
                "https://journal.example/vol/paper.pdf", data, "application/pdf"
            ),
        }
        def get(request, **kwargs):
            return replies[request.url]
        with patch("requests.Session.send", side_effect=get):
            result = self.call(doi)
        self.assertEqual(result["status"], "full_text")
        self.assertEqual(result["access_mode"], "open_access_only")
        self.assertIn("cured for 28 days", result["full_text"])
        self.assertEqual(Path(result["pdf_path"]).read_bytes(), data)
        self.assertFalse(result["login_required"])

    def test_no_login_prompt_or_proxy_cache_in_public_mode(self):
        doi = "10.1234/private"
        self.fetcher._save_cache(Paper(doi=doi, source="ezproxy", full_text="Private content. " * 150))
        url = "https://journal.example/" + doi
        with patch("requests.Session.send", return_value=response(url, b"forbidden", status=403)):
            result = self.call(url)
        self.assertEqual(result["status"], "unavailable")
        self.assertFalse(result["login_required"])
        self.assertNotIn("login", result["message"])
        self.assertEqual(result["access_issue"], "access_denied")

    def test_redirect_to_institutional_proxy_is_not_followed(self):
        url = "https://journal.example/1"
        blocked = "https://www-journal-example.eproxy.lib.hku.hk/paper"
        with patch("requests.Session.send", side_effect=[
            response(url, b"", status=302, location=blocked),
            AssertionError("must not contact the proxy"),
        ]):
            result = self.call(url)
        self.assertFalse(result["login_required"])
        self.assertEqual(result["access_issue"], "blocked_url")

    def test_retry_transient_connection_failure_once(self):
        url = "https://journal.example/10.1234/mix"
        with (
            patch("time.sleep"),
            patch("requests.Session.send", side_effect=[
                requests.ConnectionError("connection reset"),
                response(url, pdf("10.1234/mix"), "application/pdf"),
            ]) as send,
        ):
            result = self.call(url)
        self.assertEqual(result["status"], "full_text")
        self.assertEqual(send.call_count, 2)

    def test_retry_is_bounded_and_never_retries_denial_or_rate_limit(self):
        url = "https://journal.example/1"
        for failure, reason, count in [
            (requests.Timeout(), "network_error", 2),
            (requests.exceptions.SSLError(), "network_error", 1),
            (response(url, b"", status=403), "access_denied", 1),
            (response(url, b"", status=429), "rate_limited", 1),
        ]:
            with (
                self.subTest(reason=reason),
                patch("time.sleep"),
                patch("requests.Session.send", side_effect=[failure] * count) as send,
            ):
                result = self.call(url)
                self.assertEqual(result["access_issue"], reason)
                self.assertEqual(send.call_count, count)

    def test_open_mode_env_overrides_saved_login_setting(self):
        (self.root / "config.json").write_text('{"open_access_only": false}')
        self.assertTrue(getattr(Config.load(), "open_access_only", False))

    def test_mismatched_pdf_is_not_returned_saved_or_cached(self):
        url = "https://journal.example/10.1234/mix"
        wrong = response(url, pdf("10.1234/other"), "application/pdf")
        with patch("requests.Session.send", return_value=wrong):
            result = self.call(url)
        self.assertFalse(result["full_text"] or result["preview"] or result["pdf_path"])
        self.assertEqual(result["access_issue"], "doi_mismatch")
        self.assertFalse(list((self.root / "cache").iterdir()))

    def test_mismatched_html_is_not_used_even_for_download_links(self):
        url = "https://journal.example/10.1234/mix"
        page = (b'<meta name="citation_doi" content="10.1234/other">'
                b'<meta name="citation_pdf_url" content="other.pdf">'
                b'<article><h1>Unrelated paper</h1><p>' + b"Unrelated results. " * 130 + b'</p></article>')
        with patch("requests.Session.send", side_effect=[response(url, page)]):
            result = self.call(url)
        self.assertEqual(result["status"], "unavailable")
        self.assertEqual(result["access_issue"], "doi_mismatch")
        self.assertFalse(list((self.root / "cache").iterdir()))

    def test_supplements_and_cited_pdfs_are_not_the_article(self):
        url = "https://journal.example/10.1234/mix"
        page = (b'<a href="s1.pdf">Supporting information (PDF)</a>'
                b'<section id="references"><a href="old.pdf">Full text PDF</a></section>')
        with patch("requests.Session.send", side_effect=[response(url, page)]):
            result = self.call(url)
        self.assertEqual(result["access_issue"], "no_public_full_text")
        self.assertFalse(result["full_text"])

    def test_public_paper_still_works_with_hku_enabled_and_no_login(self):
        url = "https://journal.example/10.1234/mix"
        with (
            patch.dict(os.environ, PAPER_FETCHER_OPEN_ACCESS_ONLY="0", PAPER_FETCHER_CODEX="1"),
            patch("requests.Session.send", return_value=response(url, pdf("10.1234/mix"), "application/pdf")),
        ):
            result = self.call(url)
        self.assertEqual(result["status"], "full_text")
        self.assertFalse(result["login_required"])
        self.assertEqual(result["source"], "open_access")

    def test_no_unlabelled_landing_page_as_full_text(self):
        url = "https://journal.example/1"
        page = b"<main><div>" + b"Other journal articles and subscription information. " * 45 + b"</div></main>"
        with patch("requests.Session.send", return_value=response(url, page)):
            result = self.call(url)
        self.assertNotEqual(result["status"], "full_text")
        self.assertFalse(result["login_required"])
