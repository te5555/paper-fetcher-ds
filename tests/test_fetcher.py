"""Regression checks for full-text selection and local storage."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import pymupdf

from paper_fetcher import Config, Paper, PaperFetcher
from paper_fetcher.sources.public import Document
from paper_fetcher.sources.unpaywall import OAResult


class FetcherTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.config = Config(
            cache_dir=str(self.root / "cache"),
            output_dir=str(self.root / "papers"),
            cookie_path=str(self.root / "cookies.json"),
            chrome_profile_dir=str(self.root / "chrome"),
            request_delay_min=0,
            request_delay_max=0,
        )
        self.fetcher = PaperFetcher(self.config, interactive=False)
        self.addCleanup(self.fetcher.close)

    def test_short_extraction_is_a_preview_even_when_login_fails(self):
        url = "https://journal.example/preview"
        fragment = "First few sentences of the published article."
        page = Document(url, html=f'<article><div id="body">{fragment}</div></article>')
        with (
            patch("paper_fetcher.fetcher.unpaywall.check_oa",
                  return_value=OAResult(is_oa=True, html_url=url)),
            patch("paper_fetcher.fetcher.public.download", return_value=page),
        ):
            paper = self.fetcher.fetch("https://journal.example/10.1234/short")
        self.assertFalse(paper.full_text)
        self.assertEqual(paper.preview, fragment)
        self.assertNotIn("## Full Text", paper.to_markdown())
        self.assertIn(fragment, paper.to_markdown())
        self.assertIn(fragment, paper.to_text())
        self.assertFalse(list(Path(self.config.cache_dir).iterdir()))

    def test_cached_abstract_does_not_prevent_refetch(self):
        doi = "10.1234/preview"
        abstract = "This is only the abstract of the article. " * 40
        refs = [f"Reference {n}. Journal and year of publication." for n in range(40)]
        cached = Paper(doi=doi, abstract=abstract, references=refs,
                       full_text="Abstract\n" + abstract + "".join(refs))
        self.fetcher._cache_key(doi).write_text(cached.to_json())
        with patch("paper_fetcher.fetcher.unpaywall.check_oa",
                   return_value=OAResult(title="Fresh record")):
            paper = self.fetcher.fetch(f"https://journal.example/{doi}")
        self.assertFalse(paper.full_text)
        self.assertEqual(paper.title, "Fresh record")

    def test_login_status_does_not_carry_over_to_an_unresolvable_identifier(self):
        self.fetcher.fetch("https://journal.example/paper")
        self.assertTrue(self.fetcher.auth.session_expired)
        self.fetcher.fetch("invalid identifier")
        self.assertFalse(self.fetcher.auth.session_expired)

    def test_cache_clear_preserves_unrelated_files(self):
        cache = Path(self.config.cache_dir)
        cached = Paper(doi="10.1234/cached", full_text="Article. " * 200)
        self.fetcher._save_cache(cached)
        self.assertEqual(self.fetcher._load_cache(cached.doi), cached)
        unrelated = {
            "notes.json": "{}",
            "export.json": cached.to_json(),
            "a" * 32 + ".json": cached.to_json(),
            "b" * 32 + ".json": "[]",
            "c" * 32 + ".json": "{",
        }
        for name, data in unrelated.items():
            (cache / name).write_text(data)
        self.fetcher.clear_cache()
        self.assertEqual({f.name: f.read_text() for f in cache.iterdir()}, unrelated)

    def test_fetch_does_not_request_a_second_login_for_the_same_paper(self):
        self.fetcher.interactive = True
        with patch.object(self.fetcher.auth, "_browser_login", return_value=False) as browser:
            self.fetcher.fetch("https://pubs.acs.org/doi/10.1000/demo")
        self.assertEqual(browser.call_count, 1)

    def test_full_text_replaces_preview_and_is_reused(self):
        url = "https://journal.example/10.1234/full"
        body = ("The article reports the following results. " * 40).strip()
        teaser = '<div class="article-preview">Early preview</div>'
        oa = OAResult(is_oa=True, html_url=url)
        page = Document(url, html=f"<article>{teaser}<div>{body}</div></article>")
        with (
            patch("paper_fetcher.fetcher.unpaywall.check_oa", return_value=oa),
            patch("paper_fetcher.fetcher.public.download", return_value=page),
        ):
            paper = self.fetcher.fetch(url)
        self.assertEqual(paper.full_text, body)
        self.assertFalse(paper.preview)
        with patch("paper_fetcher.fetcher.unpaywall.check_oa",
                   side_effect=AssertionError("ignored cached full text")):
            self.assertEqual(self.fetcher.fetch("10.1234/full"), paper)

    def test_url_pdfs_do_not_overwrite_each_other(self):
        responses = []
        for title in ("First article", "Second article"):
            with pymupdf.open() as doc:
                doc.new_page().insert_text((40, 50), title)
                responses.append(Mock(headers={"content-type": "application/pdf"},
                                      content=doc.tobytes()))
        with (
            patch.object(self.fetcher.auth, "login", return_value=True),
            patch.object(self.fetcher.auth, "fetch", side_effect=responses),
        ):
            first = self.fetcher.fetch("https://journal.example/paper/1")
            second = self.fetcher.fetch("https://journal.example/paper/2")
        self.assertNotEqual(first.pdf_path, second.pdf_path)
        self.assertEqual(Path(first.pdf_path).read_bytes(), responses[0].content)
        self.assertEqual(Path(second.pdf_path).read_bytes(), responses[1].content)

    def test_different_doi_suffixes_do_not_share_a_pdf(self):
        first = self.fetcher._save_pdf("10.1234/foo/bar", b"first")
        second = self.fetcher._save_pdf("10.1234/foo_bar", b"second")
        self.assertNotEqual(first, second)
        self.assertEqual(first.read_bytes(), b"first")
        self.assertEqual(second.read_bytes(), b"second")

    def test_pdf_link_is_relative_to_article_directory(self):
        link = self.fetcher._find_pdf_link(
            '<a href="files/paper.pdf">Download PDF</a>',
            "https://journal.example/vol/2/index.html",
        )
        self.assertEqual(link, "https://journal.example/vol/2/files/paper.pdf")
