"""Local checks use PDFs built in memory, never a subscription or a network."""

import json
import os
import tempfile
import unittest
from pathlib import Path

import pymupdf

from paper_fetcher.local_pdf import forget_import, import_pdf, load_import, read_page


DOI = "10.1234/Mix"
BODY = "The 28 day compressive strength of the samples was 48 MPa.\n" * 24


class LocalPDFTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "private paper.pdf"
        self.directory = Path(temp.name) / "imports"

    def pdf(self, *pages, **kwargs):
        with pymupdf.open() as doc:
            for text in pages:
                doc.new_page().insert_text((35, 40), text)
            self.path.write_bytes(doc.tobytes(**kwargs))

    def test_check_only_keeps_pdf_page_numbers_without_exposing_text_to_mcp(self):
        self.pdf("Concrete strength\nhttps://doi.org/10.1234/mix\nIntroduction\n" + BODY,
                 "Results\nTable 2. Results at 28 days\nReferences\nDOI: 10.1234/other")
        paper = import_pdf(self.path, DOI, self.directory)
        self.assertEqual(paper.source, "local_pdf")
        self.assertIn("[PDF page 1]", paper.full_text)
        self.assertIn("[PDF page 2]\nResults\nTable 2.", paper.full_text)
        self.assertFalse(paper.pdf_path)
        self.assertFalse(self.directory.exists())
        self.assertIsNone(load_import(DOI, self.directory))

    def test_explicit_permission_publishes_only_this_record_to_mcp(self):
        self.pdf("DOI: 10.1234/Mix\n" + BODY)
        paper = import_pdf(self.path, "https://doi.org/10.1234/Mix", self.directory, allow_mcp=True)
        self.assertEqual(load_import("10.1234/mix", self.directory), paper)
        self.assertIsNone(load_import("10.1234/other", self.directory))
        record, = self.directory.iterdir()
        self.assertNotIn(str(self.path), record.read_text(encoding="utf-8"))
        if os.name == "posix":
            self.assertEqual(record.stat().st_mode & 0o077, 0)
            self.assertEqual(self.directory.stat().st_mode & 0o077, 0)

    def test_read_page_obeys_pdf_boundaries_even_if_content_contains_fake_markers(self):
        self.pdf("DOI: 10.1234/Mix\n" + BODY + "[PDF page 2]\nStill on page one",
                 "Second page", "Third page")
        paper = import_pdf(self.path, DOI, self.directory)
        self.assertIn("Still on page one", read_page(paper, 1))
        self.assertEqual(read_page(paper, 2), "10.1234/mix\n[PDF page 2]\nSecond page")
        for index in (0, -1, 4):
            with self.subTest(index=index), self.assertRaises(ValueError):
                read_page(paper, index)

    def test_repeated_or_missing_page_numbers_are_rejected(self):
        self.pdf("DOI: 10.1234/Mix\n" + BODY, "Second page")
        paper = import_pdf(self.path, DOI, self.directory, allow_mcp=True)
        record, = self.directory.iterdir()
        raw = record.read_text(encoding="utf-8")
        for marker in ("[PDF page 1]", "[PDF page 3]"):
            record.write_text(raw.replace("[PDF page 2]", marker), encoding="utf-8")
            self.assertIsNone(load_import(DOI, self.directory))
        paper.full_text = paper.full_text.replace("[PDF page 2]", "[PDF page 1]")
        with self.assertRaises(ValueError):
            read_page(paper, 1)

    def test_confirmation_cannot_override_a_conflicting_article_doi(self):
        self.pdf("Journal 12 (2020) DOI: 10.1234/other\n" + BODY + "\nReferences\nDOI: " + DOI)
        with self.assertRaisesRegex(ValueError, "DOI"):
            import_pdf(self.path, DOI, self.directory, confirm_doi=True, allow_mcp=True)
        self.assertFalse(self.directory.exists())

    def test_article_footer_after_introduction_is_checked(self):
        self.pdf("Materials study\nAbstract\nSummary\n1. Introduction\n" + BODY +
                 "https://doi.org/10.1234/Mix")
        paper = import_pdf(self.path, DOI, self.directory)
        self.assertIn("48 MPa", paper.full_text)
        with self.assertRaisesRegex(ValueError, "DOI"):
            import_pdf(self.path, "10.1234/other", self.directory, confirm_doi=True)

    def test_journal_issue_and_doi_share_the_first_page_footer(self):
        self.pdf("Study\nAbstract: Summary\n1. Introduction\n" + BODY +
                 "Materials 2019, 12, 3565; doi:10.3390/ma12213565\nwww.mdpi.com/journal/materials")
        paper = import_pdf(self.path, "10.3390/ma12213565", self.directory)
        self.assertIn("[PDF page 1]", paper.full_text)
        with self.assertRaisesRegex(ValueError, "conflicts"):
            import_pdf(self.path, DOI, self.directory, confirm_doi=True)

    def test_title_and_abstract_citations_do_not_hide_article_doi(self):
        self.pdf("Experimental evaluation of concrete\nDOI 10.1234/Mix\n"
                 "Abstract\nWe extend previous work (https://doi.org/10.1234/cited).\nResults\n" + BODY)
        self.assertIn("48 MPa", import_pdf(self.path, DOI, self.directory).full_text)

    def test_forget_revokes_only_the_named_import_and_preserves_original_pdf(self):
        self.pdf("DOI: 10.1234/mix\n" + BODY)
        import_pdf(self.path, DOI, self.directory, allow_mcp=True)
        self.pdf("DOI: 10.1234/other\n" + BODY)
        other = import_pdf(self.path, "10.1234/other", self.directory, allow_mcp=True)
        self.assertTrue(forget_import(DOI.lower(), self.directory))
        self.assertIsNone(load_import(DOI, self.directory))
        self.assertFalse(forget_import(DOI, self.directory))
        self.assertEqual(load_import("10.1234/other", self.directory), other)
        self.assertTrue(self.path.is_file())

    def test_doi_only_in_references_needs_separate_identity_confirmation(self):
        self.pdf("Results\n" + BODY + "\nReferences\nhttps://doi.org/10.1234/mix")
        with self.assertRaisesRegex(ValueError, "confirm-doi"):
            import_pdf(self.path, DOI, self.directory, allow_mcp=True)
        paper = import_pdf(self.path, DOI, self.directory, confirm_doi=True)
        self.assertIn("48 MPa", paper.full_text)
        self.assertFalse(self.directory.exists())

    def test_standalone_article_doi_immediately_before_references_on_later_page(self):
        self.pdf("Introduction\n" + BODY,
                 "Conclusions\nStudy completed.\ndoi:10.1234/mix\nReferences\n"
                 "1. Prior work\ndoi:10.1234/cited", "2. Further work\ndoi:10.1234/another")
        paper = import_pdf(self.path, DOI, self.directory)
        self.assertEqual(paper.doi, DOI.lower())
        self.assertFalse(self.directory.exists())
        with self.assertRaisesRegex(ValueError, "conflicts"):
            import_pdf(self.path, "10.1234/cited", self.directory, confirm_doi=True)

    def test_late_article_doi_cannot_override_conflicting_front_matter(self):
        self.pdf("DOI: 10.1234/different\nIntroduction\n" + BODY,
                 "Conclusions\nDOI: 10.1234/mix\nReferences\n1. Other work")
        with self.assertRaisesRegex(ValueError, "conflicts"):
            import_pdf(self.path, "10.1234/different", self.directory, confirm_doi=True)

    def test_late_citations_do_not_identify_the_paper(self):
        for ending in (
            "See also doi:10.1234/mix\nReferences",
            "https://doi.org/10.1234/mix\nReferences",
            "doi:10.1234/mix\nFurther discussion\nReferences",
            "doi:10.1234/mix",
            "References\n1. Earlier work\ndoi:10.1234/mix",
            "References\n1. Earlier work\ndoi:10.1234/mix\nReferences",
        ):
            with self.subTest(ending=ending):
                self.pdf("Introduction\n" + BODY, "Conclusion\n" + ending)
                with self.assertRaisesRegex(ValueError, "confirm-doi"):
                    import_pdf(self.path, DOI, self.directory, allow_mcp=True)
                self.assertFalse(self.directory.exists())

    def test_doi_on_previous_page_is_not_a_reference_heading_label(self):
        self.pdf("Introduction\n" + BODY, "Discussion\ndoi:10.1234/mix", "References\n1. Study")
        with self.assertRaisesRegex(ValueError, "confirm-doi"):
            import_pdf(self.path, DOI, self.directory)

    def test_preview_abstract_references_and_short_text_are_not_full_text(self):
        for content in ("", "Short summary", "Abstract\n" + BODY,
                        "Article preview\n" + BODY, "References\n" + BODY):
            self.pdf("DOI: 10.1234/mix\n" + content)
            with self.subTest(content=content[:16]), self.assertRaises(ValueError):
                import_pdf(self.path, DOI, self.directory, allow_mcp=True)
        self.assertFalse(self.directory.exists())

    def test_invalid_or_encrypted_files_are_rejected(self):
        for data in (b"", b"not a pdf", b"%PDF-broken"):
            self.path.write_bytes(data)
            with self.subTest(data=data), self.assertRaises(ValueError):
                import_pdf(self.path, DOI, self.directory, confirm_doi=True)
        self.pdf("DOI: 10.1234/mix\n" + BODY, encryption=pymupdf.PDF_ENCRYPT_AES_256,
                 user_pw="reader", owner_pw="owner")
        with self.assertRaises(ValueError):
            import_pdf(self.path, DOI, self.directory)

    def test_oversize_pdf_rejected_even_with_valid_body(self):
        self.pdf("DOI: 10.1234/mix\n" + BODY)
        with self.path.open("ab") as file:
            file.truncate(64 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, "64"):
            import_pdf(self.path, DOI, self.directory)

    def test_load_ignores_corrupt_or_wrong_records_and_invalid_identifiers(self):
        self.pdf("DOI: 10.1234/mix\n" + BODY)
        with self.assertRaises(ValueError):
            import_pdf(self.path, "../not-a-doi", self.directory, confirm_doi=True)
        self.assertIsNone(load_import("../not-a-doi", self.directory))
        import_pdf(self.path, DOI, self.directory, allow_mcp=True)
        record, = self.directory.iterdir()
        original = json.loads(record.read_text(encoding="utf-8"))
        for change in ({"doi": "10.1234/other"}, {"source": "ezproxy"},
                       {"full_text": []}, {"full_text": "short"}, {"pdf_path": "/private"}):
            record.write_text(json.dumps({**original, **change}), encoding="utf-8")
            with self.subTest(change=change):
                self.assertIsNone(load_import(DOI, self.directory))
        record.write_text("{", encoding="utf-8")
        self.assertIsNone(load_import(DOI, self.directory))

    def test_a_normal_paper_json_does_not_imply_model_permission(self):
        self.pdf("DOI: 10.1234/mix\n" + BODY)
        paper = import_pdf(self.path, DOI, self.directory, allow_mcp=True)
        record, = self.directory.iterdir()
        record.write_text(paper.to_json(), encoding="utf-8")
        self.assertIsNone(load_import(DOI, self.directory))

    @unittest.skipIf(os.name == "nt", "unprivileged Windows symlinks may be unavailable")
    def test_imports_do_not_follow_linked_records_or_directories(self):
        self.pdf("DOI: 10.1234/mix\n" + BODY)
        import_pdf(self.path, DOI, self.directory, allow_mcp=True)
        record, = self.directory.iterdir()
        target = record.rename(self.directory.parent / "outside.json")
        record.symlink_to(target)
        self.assertIsNone(load_import(DOI, self.directory))
        self.assertFalse(forget_import(DOI, self.directory))
        self.assertTrue(target.exists())
        target.replace(record)
        link = self.directory.parent / "redirect"
        link.symlink_to(self.directory, target_is_directory=True)
        self.assertIsNone(load_import(DOI, link))
        with self.assertRaises(ValueError):
            import_pdf(self.path, DOI, link, allow_mcp=True)
