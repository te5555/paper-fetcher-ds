"""Offline checks for resolving arXiv and DOI inputs."""

from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pymupdf
import requests
from typer.testing import CliRunner

from paper_fetcher.cli import app
from paper_fetcher.config import Config
from paper_fetcher.fetcher import PaperFetcher
from paper_fetcher.sources import arxiv


def response(url, status=200, body=b""):
    result = requests.Response()
    result.url = url
    result.status_code = status
    result.raw = BytesIO(body)
    return result


class IdentifierTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with patch("paper_fetcher.config.DEFAULT_BASE_DIR", Path(tmp.name)):
            config = Config(request_delay_min=0, request_delay_max=0)
        self.fetcher = PaperFetcher(config, interactive=False)
        self.addCleanup(self.fetcher.close)

    def test_arxiv_fetch_preserves_version_in_metadata_and_pdf(self):
        with pymupdf.open() as doc:
            page = doc.new_page()
            page.insert_text((40, 50), "Version two, full paper body text.\n" * 35)
            pdf = doc.tobytes()

        def get(url, **kwargs):
            if url == arxiv.ARXIV_API:
                self.assertEqual(kwargs["params"]["id_list"], "2301.08745v2")
                return response(url, body=(
                    b'<feed xmlns="http://www.w3.org/2005/Atom">'
                    b'<entry><title>Version two</title></entry></feed>'
                ))
            self.assertEqual(url, "https://arxiv.org/pdf/2301.08745v2.pdf")
            return response(url, body=pdf)

        for identifier in ("arxiv:2301.08745v2", "https://arxiv.org/abs/2301.08745v2"):
            with self.subTest(identifier=identifier), patch("requests.get", side_effect=get):
                paper = self.fetcher.fetch(identifier)
                self.assertEqual(paper.source, "arxiv")
                self.assertEqual(paper.title, "Version two")
                self.assertEqual(paper.url, "https://arxiv.org/abs/2301.08745v2")
                self.assertIn("full paper body text", paper.full_text)
                self.assertEqual(Path(paper.pdf_path).read_bytes(), pdf)

    def test_arxiv_ids_require_an_exact_match(self):
        for identifier, expected in [
            ("2301.08745", "2301.08745"),
            ("arXiv:hep-ph/0601001v1", "hep-ph/0601001v1"),
            ("https://arxiv.org/pdf/2301.08745v2.pdf?download=1", "2301.08745v2"),
            ("10.1000/2301.08745", None),
            ("https://publisher.example/pdf/2301.08745", None),
            ("arxiv:2301.087456", None),
        ]:
            with self.subTest(identifier=identifier):
                self.assertEqual(arxiv.extract_arxiv_id(identifier), expected)

    def test_cli_arxiv_fetch_needs_no_unpaywall_email_and_emits_json(self):
        with (
            patch("paper_fetcher.cli._setup_logging"),
            patch("paper_fetcher.cli.Config.load", return_value=self.fetcher.config),
            patch.object(arxiv, "fetch_metadata", return_value={"title": "A [test] article"}),
            patch.object(arxiv, "download_pdf", return_value=False),
        ):
            result = CliRunner().invoke(app, ["fetch", "arxiv:2301.08745", "--format", "json"])
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(json.loads(result.stdout)["title"], "A [test] article")

    def test_noninteractive_fetch_does_not_open_login_browser(self):
        with (
            patch("paper_fetcher.cli._setup_logging"),
            patch("paper_fetcher.cli.Config.load", return_value=self.fetcher.config),
            patch("paper_fetcher.auth.EZProxyAuth._browser_login",
                  side_effect=AssertionError("interactive login in a pipeline")),
        ):
            result = CliRunner().invoke(app, ["fetch", "https://journal.example/article"])
        self.assertEqual(result.exit_code, 0, result.exception)
        self.assertEqual(json.loads(result.stdout)["full_text"], "")

    def test_publisher_refusing_head_still_reaches_proxy(self):
        publisher = "https://publisher.example/article"
        with patch("requests.head", return_value=response(publisher, 403)):
            paper = self.fetcher.fetch("10.1000/2301.08745")
        self.assertEqual(paper.doi, "10.1000/2301.08745")
        self.assertEqual(paper.url, publisher)
        self.assertTrue(self.fetcher.auth.session_expired)

    def test_doi_url_retries_rejected_head_with_streaming_get(self):
        resolver = "https://doi.org/10.1000/example"
        publisher = "https://publisher.example/article"
        result = response(publisher)
        with (
            patch("requests.head", return_value=response(resolver, 405)),
            patch("requests.get", return_value=result) as get,
        ):
            paper = self.fetcher.fetch(resolver + "?source=test#page=1")
        self.assertEqual(paper.doi, "10.1000/example")
        self.assertEqual(paper.url, publisher)
        self.assertEqual(get.call_args.args[0], resolver)
        self.assertTrue(get.call_args.kwargs["stream"])
        self.assertTrue(result.raw.closed)

    def test_missing_doi_does_not_prompt_for_login(self):
        missing = response("https://doi.org/10.1000/missing", 404)
        with patch("requests.head", return_value=missing), patch("requests.get", return_value=missing):
            paper = self.fetcher.fetch("https://dx.doi.org/10.1000/missing")
        self.assertFalse(paper.url)
        self.assertFalse(self.fetcher.auth.session_expired)
