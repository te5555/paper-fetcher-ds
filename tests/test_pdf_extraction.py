"""Exercise both PDF entry points without downloading a document."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

from paper_fetcher.extractors import pdf_extractor


class PdfExtractionTests(unittest.TestCase):
    def _check_pdf(self, data, expected):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "paper.pdf"
            path.write_bytes(data)
            with self.subTest(source="file"):
                self.assertEqual(pdf_extractor.extract_text(path), expected)
            with self.subTest(source="download"):
                self.assertEqual(pdf_extractor.extract_from_bytes(data), expected)

    def test_password_required_is_an_unavailable_text_layer(self):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 60), "Article")
            data = doc.tobytes(
                encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="reader"
            )
        self._check_pdf(data, "")

    def test_failed_page_does_not_publish_partial_text(self):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 60), "First page.")
            doc.new_page().insert_text((40, 60), "Last page.")
            data = doc.tobytes()
        self._check_pdf(data, "First page.\nLast page.")
        get_text = pymupdf.Page.get_text

        def read_page(page, *args, **kwargs):
            if page.number == 1:
                raise RuntimeError("Damaged content stream")
            return get_text(page, *args, **kwargs)

        with patch.object(pymupdf.Page, "get_text", read_page):
            self._check_pdf(data, "")
