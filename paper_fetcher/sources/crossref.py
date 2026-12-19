"""Crossref metadata and version-of-record license lookup."""

from datetime import date, datetime, timezone
import re
from urllib.parse import quote
from bs4 import BeautifulSoup
import requests
from .semantic_scholar import SearchResult
from .unpaywall import OAResult

BASE = "https://api.crossref.org/works"
_CC_LICENSE = re.compile(
    r"https?://(?:www\.)?creativecommons\.org/"
    r"(?:licenses/by(?:-nc)?(?:-sa|-nd)?/(?:[1234]\.0|2\.5)|publicdomain/zero/1\.0)/?",
    re.I,
)


def _get(url, params):
    try:
        response = requests.get(
            url,
            params=params,
            timeout=25,
            headers={
                "User-Agent": "HKUPapers-DSH/1.0 (https://github.com/te5555/paper-fetcher-ds)"
            },
        )
        if response.status_code == 404:
            return None
        if response.status_code == 429:
            raise RuntimeError("Crossref rate limit reached. Retry later.")
        response.raise_for_status()
        return response.json()["message"]
    except (requests.RequestException, ValueError, KeyError):
        raise RuntimeError("Crossref lookup failed. Retry later.") from None


def _record(item):
    def clean(s):
        return BeautifulSoup(s, "html.parser").get_text(" ", strip=True) if s else ""

    def first(key):
        return clean((item.get(key) or [""])[0])

    names = [
        a.get("name") or " ".join(x for x in (a.get("given"), a.get("family")) if x)
        for a in item.get("author") or []
    ]
    dates = (item.get("published") or {}).get("date-parts") or [[]]
    return SearchResult(
        title=first("title") or "(untitled)",
        authors=[n for n in names if n],
        year=dates[0][0] if dates[0] else None,
        abstract=clean(item.get("abstract")),
        doi=item.get("DOI", ""),
        journal=first("container-title"),
        publication_type=item.get("type") or "",
        citation_count=item.get("is-referenced-by-count", 0),
    )


def search(query, limit=10, year_range=None):
    params = {"query.bibliographic": query, "rows": limit}
    if year_range:
        if not re.fullmatch(r"(?:[0-9]{4}(?:-[0-9]{0,4})?|-[0-9]{4})", year_range):
            raise ValueError("Use YYYY, YYYY-YYYY, YYYY- or -YYYY")
        start, sep, end = year_range.partition("-")
        end = end if sep else start
        if (end and len(end) != 4) or (start and end and start > end):
            raise ValueError("Invalid year range")
        params["filter"] = ",".join(
            prefix + year
            for prefix, year in [("from-pub-date:", start), ("until-pub-date:", end)]
            if year
        )
    data = _get(BASE, params)
    if data is None:
        raise RuntimeError("Crossref search unavailable")
    return [_record(row) for row in data["items"]]


def _work(doi):
    if not re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi):
        raise ValueError("Use a DOI, such as 10.1038/nphys1509")
    return _get(BASE + "/" + quote(doi, safe="/"), {})


def get_paper(paper_id):
    item = _work(paper_id.removeprefix("DOI:").strip())
    return _record(item) if item else None


def _open_vor(licenses) -> bool:
    """Only the most recent effective terms for the published version apply."""
    if not isinstance(licenses, list):
        return False
    today = datetime.now(timezone.utc).date()
    current: list[bool] = []
    latest = date.min
    for entry in licenses:
        if not isinstance(entry, dict) or entry.get("content-version") != "vor":
            continue
        try:
            start = date(*entry["start"]["date-parts"][0])
            if start > today or start < latest:
                continue
            end = date(*entry["end"]["date-parts"][0]) if "end" in entry else None
        except (KeyError, ValueError, TypeError, IndexError, OverflowError):
            return False
        if start > latest:
            latest = start
            current.clear()
        cc = _CC_LICENSE.fullmatch(str(entry.get("URL")))
        current.append((end is None or today < end) and cc is not None)
    return bool(current) and all(current)


def check_oa(doi: str) -> OAResult:
    """Check the exact work's license without fetching a publisher or TDM link."""
    item = _work(doi)
    if not isinstance(item, dict) or str(item.get("DOI")).casefold() != doi.casefold():
        return OAResult()
    record = _record(item)
    result = OAResult(
        title=record.title, authors=record.authors, journal=record.journal, year=record.year,
        abstract=record.abstract,
    )
    if _open_vor(item.get("license")):
        result.is_oa = True
        result.source = "publisher"
        result.html_url = "https://doi.org/" + quote(doi, safe="/")
    return result
