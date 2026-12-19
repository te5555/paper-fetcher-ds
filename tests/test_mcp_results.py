"""Offline checks for MCP responses and configuration changes between requests."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from paper_fetcher import config, mcp_server
from paper_fetcher.fetcher import PaperFetcher
from paper_fetcher.models import Paper
from paper_fetcher.sources import crossref, unpaywall


class MCPResultsTests(unittest.IsolatedAsyncioTestCase):
    async def test_login_hint_preserves_abstract_in_every_format(self):
        paper = Paper(doi="10.1000/demo", title="Example", abstract="Study summary")
        fetcher = Mock()
        fetcher.fetch.return_value = paper
        fetcher._auth.session_expired = True
        with patch.object(mcp_server, "_get_fetcher", return_value=fetcher):
            for output in ("markdown", "text", "json"):
                with self.subTest(output=output):
                    reply = await mcp_server.fetch_paper(paper.doi, output)
                    self.assertIn("Study summary", reply)
                    if output == "json":
                        data = json.loads(reply)
                        self.assertEqual(data["status"], "metadata_only")
                        self.assertTrue(data["login_required"])
                        self.assertIn("login", data["message"])
                        self.assertEqual(Paper.from_json(data), paper)
                    else:
                        self.assertIn("login", reply)

    async def test_json_distinguishes_success_and_failure_without_login(self):
        fetcher = Mock()
        fetcher._auth = None
        with patch.object(mcp_server, "_get_fetcher", return_value=fetcher):
            for text, expected in [("", "unavailable"), ("Article body. " * 100, "full_text")]:
                with self.subTest(expected=expected):
                    fetcher.fetch.return_value = Paper(doi="10.1000/demo", full_text=text)
                    reply = await mcp_server.fetch_paper("10.1000/demo", "json")
                    data = json.loads(reply)
                    self.assertEqual(data["status"], expected)
                    self.assertFalse(data["login_required"])
                    self.assertEqual(data["full_text"], text)

    async def test_partial_text_remains_a_preview_when_login_is_needed(self):
        fetcher = Mock()
        fetcher.fetch.return_value = Paper(abstract="Summary", preview="Opening paragraph")
        fetcher._auth.session_expired = True
        with patch.object(mcp_server, "_get_fetcher", return_value=fetcher):
            data = json.loads(await mcp_server.fetch_paper("10.1000/demo", "json"))
        self.assertEqual(data["status"], "preview")
        self.assertEqual(data["preview"], "Opening paragraph")
        self.assertFalse(data["full_text"])
        self.assertTrue(data["login_required"])

    async def test_saved_email_enables_unpaywall_on_next_request(self):
        response = Mock(status_code=200)
        response.json.return_value = {"title": "Unpaywall record", "is_oa": False}
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(config, "DEFAULT_BASE_DIR", Path(tmp)),
            patch.object(mcp_server, "_fetcher", None),
            patch.object(PaperFetcher, "_resolve_doi", return_value=None),
            patch.object(unpaywall.requests, "get", return_value=response),
        ):
            before = await mcp_server.fetch_paper("10.1000/demo", "json")
            config.Config(email="reader@example.org").save()
            after = await mcp_server.fetch_paper("10.1000/demo", "json")
        self.assertEqual(json.loads(before)["title"], "")
        self.assertEqual(json.loads(after)["title"], "Unpaywall record")

    async def test_crossref_type_reaches_search_and_metadata(self):
        item = {"DOI": "10.1000/demo", "title": ["Example"], "type": "book-chapter"}
        with patch.object(crossref, "_get", side_effect=[{"items": [item]}, item]):
            results = await mcp_server.search_papers("Example", source="crossref")
            metadata = await mcp_server.get_paper_metadata(item["DOI"], source="crossref")
        self.assertIn("book-chapter", results)
        self.assertIn("book-chapter", metadata)
