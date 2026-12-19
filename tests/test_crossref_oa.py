"""Crossref license checks for anonymous version-of-record access."""

import unittest
from unittest.mock import patch

from paper_fetcher.sources import crossref
from paper_fetcher.sources.unpaywall import OAResult


DOI = "10.3390/ma12213565"
CC = {
    "start": {"date-parts": [[2019, 10, 30]]},
    "content-version": "vor",
    "URL": "https://creativecommons.org/licenses/by/4.0/",
}


class CrossrefOATests(unittest.TestCase):
    def lookup(self, *licenses):
        work = {
            "DOI": DOI, "license": list(licenses),
            "title": ["Concrete <i>research</i>"],
            "author": [{"given": "A.", "family": "Smith"}],
            "published": {"date-parts": [[2019]]}, "container-title": ["Materials"],
            "URL": "https://publisher.example/other",
            "link": [{"URL": "https://publisher.example/other.pdf"}],
        }
        with patch.object(crossref, "_get", return_value=work) as get:
            result = crossref.check_oa(DOI)
        get.assert_called_once_with(crossref.BASE + "/" + DOI, {})
        return result

    def test_open_vor_only_refers_to_canonical_doi(self):
        result = self.lookup(CC, {**CC, "content-version": "tdm", "URL": "other"})
        self.assertTrue(result.is_oa)
        self.assertEqual(result.html_url, "https://doi.org/" + DOI)
        self.assertEqual(result.pdf_url, "")
        self.assertEqual(result.source, "publisher")
        self.assertEqual(result.authors, ["A. Smith"])
        self.assertEqual(result.journal, "Materials")
        self.assertEqual(result.year, 2019)

    def test_non_public_or_unclear_licenses_only_return_metadata(self):
        for changes in [
            {"content-version": "tdm"}, {"content-version": "am"}, {"content-version": None},
            {"URL": "https://creativecommons.org.example.org/licenses/by/4.0/"},
            {"URL": "https://creativecommons.org/licenses/not-a-license/4.0/"},
            {"URL": "https://publisher.example/terms"},
            {"start": {"date-parts": [[2999, 1, 1]]}}, {"start": None},
            {"start": {"date-parts": [[2019, 15, 1]]}},
            {"end": {"date-parts": [[2020, 1, 1]]}},
        ]:
            with self.subTest(changes=changes):
                result = self.lookup({**CC, **changes})
                self.assertFalse(result.is_oa)
                self.assertFalse(result.html_url or result.pdf_url)
                self.assertEqual(result.title, "Concrete research")
        self.assertFalse(self.lookup().is_oa)

    def test_superseding_or_conflicting_vor_license_stops_download(self):
        closed = dict(CC, URL="https://publisher.example/terms")
        self.assertFalse(self.lookup(CC, closed).is_oa)
        self.assertFalse(self.lookup(dict(closed, start={"date-parts": [[2020, 1, 1]]}), CC).is_oa)
        self.assertTrue(self.lookup(dict(closed, start={"date-parts": [[2018, 1, 1]]}), CC).is_oa)

    def test_doi_is_checked_case_insensitively_and_quoted(self):
        cc0 = dict(CC, URL="http://creativecommons.org/publicdomain/zero/1.0/")
        work = {"DOI": "10.1234/abc?x#y", "license": [cc0]}
        with patch.object(crossref, "_get", return_value=work) as get:
            result = crossref.check_oa("10.1234/ABC?x#y")
            get.assert_called_once_with(crossref.BASE + "/10.1234/ABC%3Fx%23y", {})
            self.assertEqual(result.html_url, "https://doi.org/10.1234/ABC%3Fx%23y")
            self.assertEqual(crossref.check_oa(DOI), OAResult())

    def test_malformed_responses_cannot_enable_access(self):
        for work in [{"DOI": True}, {"DOI": DOI, "license": True}, {"DOI": DOI, "license": [None]}]:
            with self.subTest(work=work), patch.object(crossref, "_get", return_value=work):
                self.assertFalse(crossref.check_oa(DOI).is_oa)

    def test_404_distinct_from_transient_failure(self):
        with patch.object(crossref, "_get", side_effect=[None, RuntimeError("rate limit")]):
            self.assertEqual(crossref.check_oa(DOI), OAResult())
            with self.assertRaisesRegex(RuntimeError, "rate limit"):
                crossref.check_oa(DOI)
