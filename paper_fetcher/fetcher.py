"""Core paper fetching logic."""

import hashlib
import json
import logging
import random
import re
import time
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlparse, urlsplit, urlunparse

import requests
from bs4 import BeautifulSoup, SoupStrainer

from .auth import EZProxyAuth
from .config import Config
from .extractors import html_extractor, pdf_extractor
from .institutions import nju
from .local_pdf import load_import
from .models import DOI_PATTERN, MIN_FULLTEXT_LEN, Paper
from .sources import arxiv, public, unpaywall

logger = logging.getLogger(__name__)

DOI_HOSTS = {"doi.org", "dx.doi.org"}
EZPROXY_DOMAIN = "eproxy.lib.hku.hk"


def _different_doi(text: str, expected: str) -> bool:
    """Compare an explicit DOI label near the top, ignoring citations in the body."""
    header = re.split(r"(?im)^\s*(?:abstract|introduction|references)\b", text[:1800])[0]
    match = re.search(r"(?im)^\s*(?:doi\s*:\s*|https?://(?:dx\.)?doi\.org/)(10\.\d{4,9}/\S+)", header)
    if not match:
        return False
    found = unquote(match.group(1)).rstrip(".,;").casefold()
    return found != expected.rstrip(".,;").casefold()


def _wrong_article(html: str, paper: Paper) -> bool:
    """Check the publisher's article identifier before following links or using text."""
    if not paper.doi or "citation_doi" not in html.lower():
        return False
    tags = BeautifulSoup(html, "lxml", parse_only=SoupStrainer("meta"))
    for meta in tags.find_all("meta", attrs={"name": re.compile("^citation_doi$", re.I)}):
        value = unquote(meta.get("content", "")).strip()
        if DOI_PATTERN.fullmatch(value):
            value = "doi: " + value
        if _different_doi(value, paper.doi):
            paper.access_issue = "doi_mismatch"
            return True
    return False


def _has_full_text(paper: Paper) -> bool:
    """Exclude known metadata, including references embedded in older caches."""
    text = (paper.full_text or "").strip()
    if len(text) < MIN_FULLTEXT_LEN:
        return False
    if paper.abstract or paper.references:
        text = " ".join(text.split())
        for part in (paper.abstract, *(paper.references or [])):
            if isinstance(part, str) and part:
                text = text.replace(" ".join(part.split()), "").strip()
                if len(text) < MIN_FULLTEXT_LEN:
                    return False
    return len(text) >= MIN_FULLTEXT_LEN


# ── Publisher PDF URL templates ──
# Given a DOI like "10.1021/acsami.8b13329", construct direct PDF URL.
PUBLISHER_PDF_TEMPLATES = {
    "pubs.acs.org":             "https://pubs.acs.org/doi/pdf/{doi}",
    "onlinelibrary.wiley.com":  "https://onlinelibrary.wiley.com/doi/pdfdirect/{doi}",
    "pubs.rsc.org":             "https://pubs.rsc.org/en/content/articlepdf/{year}/{journal_code}/{doi_suffix}",
    "www.tandfonline.com":      "https://www.tandfonline.com/doi/pdf/{doi}",
    "www.nature.com":           "https://www.nature.com/articles/{doi_suffix}.pdf",
    "link.springer.com":        "https://link.springer.com/content/pdf/{doi}.pdf",
}


class PaperFetcher:
    """Main class for fetching academic papers."""

    def __init__(self, config: Config | None = None, interactive: bool = True):
        self.config = config or Config.load()
        self.config.ensure_dirs()
        self._auth: EZProxyAuth | None = None
        self._last_request_time = 0.0
        # When False (e.g. MCP server), never open a login browser; instead
        # report that EZproxy login is required so the user can run it manually.
        self.interactive = interactive

    @property
    def auth(self) -> EZProxyAuth:
        if self.config.institution == "nju":
            raise RuntimeError("NJU access uses manual CARSI or VPN only.")
        if self._auth is None:
            self._auth = EZProxyAuth(self.config)
        return self._auth

    def fetch(self, identifier: str, use_cache: bool = True) -> Paper:
        """Fetch a paper by DOI, arXiv ID or URL.

        Args:
            identifier: DOI, arXiv ID, article URL, or EZproxy URL.
            use_cache: Whether to check/use cached results.

        Returns:
            Paper object with extracted content.
        """
        if self._auth is not None:
            self._auth.session_expired = False

        doi = self._parse_doi(identifier)
        if doi and self.config.institution == "nju":
            # User-approved imports are separate from cache and rechecked on
            # every call. Revocation must take effect even for a running MCP.
            imported = load_import(doi, nju.imports_dir())
            if imported:
                return imported

        # Check cache — only return if the cached result has real full text
        if use_cache and doi:
            cached = self._load_cache(doi)
            if cached and self.config.open_access_only and cached.source not in {"open_access", "arxiv"}:
                cached = None
            if cached and self.config.institution == "nju" and cached.source != "arxiv":
                if cached.oa_evidence not in ("crossref", "unpaywall"):
                    cached = None
            if cached and _has_full_text(cached):
                logger.info("Loaded from cache (good full text): %s", doi)
                return cached
            elif cached:
                logger.info("Cached content incomplete, re-fetching: %s", doi)

        arxiv_id = arxiv.extract_arxiv_id(identifier)
        if arxiv_id:
            paper = self._fetch_arxiv(arxiv_id, Paper())
        else:
            paper = self._fetch_article(identifier, doi)

        if _has_full_text(paper):
            paper.preview = ""
            paper.access_issue = ""
            self._save_cache(paper)
        elif paper.full_text:
            # Keep partial text visible without reporting a successful fetch.
            if paper.full_text.strip() != (paper.abstract or "").strip():
                paper.preview = paper.preview or paper.full_text
            paper.full_text = ""
        return paper

    def _fetch_article(self, identifier: str, doi: str | None) -> Paper:
        url = self._parse_url(identifier)
        paper = Paper(doi=doi or "", url=url or "")
        if self.config.institution == "nju":
            # No arbitrary URL fetches, even when a campus IP grants access.
            paper.url = ""
            if not doi:
                paper.access_issue = "doi_required" if url else "invalid_identifier"
                return paper

        if doi or self.config.try_public_article:
            self._try_open_access(paper)
            if self.config.open_access_only and not _has_full_text(paper) and not paper.access_issue:
                paper.access_issue = "no_public_full_text"
            if self.config.open_access_only or _has_full_text(paper):
                return paper

        # Step 2: Resolve DOI to URL if needed
        if doi and not url:
            url = self._resolve_doi(doi)

        # Normalize redirect-stub URLs (e.g. linkinghub.elsevier.com) to real article pages
        if url:
            url = self._normalize_publisher_url(url)
            paper.url = url

        if not url:
            logger.error("Could not determine URL for: %s", identifier)
            return paper

        # Step 3: Try direct publisher PDF URL construction (before EZproxy HTML)
        if doi and not paper.pdf_path:
            pdf_paper = self._try_publisher_pdf(doi, url, paper)
            if pdf_paper and _has_full_text(pdf_paper):
                return pdf_paper
            if self._auth is not None and self._auth.session_expired:
                # Both the PDF and HTML requests require the same login.
                return paper

        # Step 4: Fetch via EZproxy
        self._rate_limit()
        return self._fetch_via_ezproxy(url, paper)

    def _try_open_access(self, paper: Paper) -> None:
        """Check declared OA locations, then public article links when enabled."""
        urls = []
        if paper.doi:
            if self.config.institution == "nju":
                oa = nju.lookup(paper, self.config.email)
            else:
                oa = unpaywall.check_oa(paper.doi, email=self.config.email)
            paper.title, paper.authors = oa.title, oa.authors or []
            paper.journal, paper.year = oa.journal, oa.year
            paper.abstract = oa.abstract
            if oa.is_oa:
                for url in (oa.pdf_url, oa.html_url):
                    if not url:
                        continue
                    arxiv_id = arxiv.extract_arxiv_id(url)
                    if arxiv_id:
                        self._fetch_arxiv(arxiv_id, paper)
                        return
                    urls.append(url)

        if self.config.try_public_article:
            if paper.url:
                urls.append(paper.url)
            elif paper.doi:
                urls.append("https://doi.org/" + quote(paper.doi, safe="/:;()"))
            else:
                paper.access_issue = "invalid_identifier"
                return

        proxy = urlsplit(self.config.proxy_base).hostname or ""
        seen = set()
        pdf_links = set()
        while urls:
            url = urls.pop(0)
            if url in seen:
                continue
            seen.add(url)
            self._rate_limit()
            try:
                if self.config.institution == "nju":
                    doc = public.download(url, proxy, blocked_domains=nju.BLOCKED_DOMAINS)
                else:
                    doc = public.download(url, proxy)
            except public.AccessError as exc:
                paper.access_issue = str(exc)
                if paper.access_issue == "rate_limited":
                    break
                continue

            seen.add(doc.url)
            if doc.html and _wrong_article(doc.html, paper):
                continue
            paper.url = doc.url
            paper.source = "open_access"
            if doc.pdf:
                self._accept_pdf(paper, doc.pdf, doc.url)
            elif doc.html and url not in pdf_links:
                self._apply_extracted(paper, html_extractor.extract(doc.html, doc.url))
                if not _has_full_text(paper):
                    link = self._find_pdf_link(doc.html, doc.url)
                    if link and link not in seen:
                        pdf_links.add(link)
                        urls.insert(0, link)
            if _has_full_text(paper):
                return

    def _accept_pdf(self, paper: Paper, data: bytes, url: str) -> bool:
        """Reject mismatched files before saving or exposing their content."""
        text = pdf_extractor.extract_from_bytes(data)
        if not text:
            paper.access_issue = "unreadable_pdf"
            return False
        if paper.doi and _different_doi(text, paper.doi):
            paper.access_issue = "doi_mismatch"
            return False
        path = self._save_pdf(paper.doi, data, url=url)
        paper.pdf_path = str(path) if path else ""
        if not _has_full_text(paper):
            paper.full_text = text
            paper.figures = pdf_extractor.extract_figures_from_text(text)
        return True

    def _fetch_arxiv(self, arxiv_id: str, paper: Paper) -> Paper:
        """Fetch paper from arXiv."""
        logger.info("Fetching from arXiv: %s", arxiv_id)
        paper.source = "arxiv"
        paper.url = f"{arxiv.ARXIV_ABS_BASE}/{arxiv_id}"

        # Get metadata
        meta = arxiv.fetch_metadata(arxiv_id)
        if meta:
            paper.title = paper.title or meta.get("title", "")
            paper.authors = paper.authors or meta.get("authors", [])
            paper.abstract = meta.get("abstract", "")
            paper.year = paper.year or meta.get("year")

        # Download PDF
        pdf_path = Path(self.config.output_dir) / f"arxiv_{arxiv_id.replace('/', '_')}.pdf"
        if arxiv.download_pdf(arxiv_id, str(pdf_path)):
            paper.pdf_path = str(pdf_path)
            paper.full_text = pdf_extractor.extract_text(pdf_path)
            paper.figures = pdf_extractor.extract_figures_from_text(paper.full_text)

        return paper

    def _try_publisher_pdf(self, doi: str, resolved_url: str, paper: Paper) -> Paper | None:
        """Try to directly construct and download the publisher PDF URL.

        Many publishers have predictable PDF URL patterns.
        We try these via EZproxy before falling back to HTML extraction.
        """
        parsed = urlparse(resolved_url)
        hostname = parsed.netloc.lower()

        # Determine which template to use
        pdf_url = None
        doi_suffix = doi.split("/", 1)[-1] if "/" in doi else doi

        if "pubs.acs.org" in hostname:
            pdf_url = f"https://pubs.acs.org/doi/pdf/{doi}"
        elif "onlinelibrary.wiley.com" in hostname:
            pdf_url = f"https://onlinelibrary.wiley.com/doi/pdfdirect/{doi}"
        elif "tandfonline.com" in hostname:
            pdf_url = f"https://www.tandfonline.com/doi/pdf/{doi}?needAccess=true"
        elif "nature.com" in hostname:
            pdf_url = f"https://www.nature.com/articles/{doi_suffix}.pdf"
        elif "link.springer.com" in hostname:
            pdf_url = f"https://link.springer.com/content/pdf/{doi}.pdf"
        elif "pubs.rsc.org" in hostname:
            # RSC uses article-specific suffix, try the resolved URL pattern
            pdf_url = resolved_url.replace("/articlelanding/", "/articlepdf/")
            if pdf_url == resolved_url:
                pdf_url = None  # Pattern didn't match
        elif "sciencedirect.com" in hostname:
            m = re.search(r"/pii/([A-Za-z0-9()\-]+)", parsed.path)
            if m:
                pdf_url = (
                    f"https://www.sciencedirect.com/science/article/pii/"
                    f"{m.group(1)}/pdfft?isDTMRedir=true&download=true"
                )

        if not pdf_url:
            return None

        logger.info("Trying constructed publisher PDF URL: %s", pdf_url)

        # Ensure authenticated
        if not self.auth.login(interactive=self.interactive):
            logger.error("EZproxy authentication failed.")
            return None

        self._rate_limit()
        try:
            resp = self.auth.fetch(pdf_url)
            resp.raise_for_status()
            ct = resp.headers.get("content-type", "").lower()

            # ScienceDirect /pdfft may return a small HTML page that redirects
            # to the real PDF on sciencedirectassets.com — follow it once.
            if "html" in ct:
                redirect_url = self._extract_pdf_redirect(resp.text)
                if redirect_url:
                    redirect_url = urljoin(resp.url, redirect_url)
                    logger.info("Following intermediate PDF redirect: %s", redirect_url)
                    self._rate_limit()
                    resp = self.auth.fetch(redirect_url)
                    resp.raise_for_status()
                    ct = resp.headers.get("content-type", "").lower()

            if "pdf" in ct and len(resp.content) > 10000:
                if self._accept_pdf(paper, resp.content, url=resolved_url):
                    paper.source = "ezproxy"
                    return paper
            else:
                logger.info(
                    "Publisher PDF URL returned non-PDF or too small (ct=%s, size=%d)",
                    ct, len(resp.content),
                )
        except requests.RequestException as e:
            logger.warning("Failed to fetch publisher PDF: %s", e)

        return None

    def _fetch_via_ezproxy(self, url: str, paper: Paper) -> Paper:
        """Fetch paper through EZproxy authenticated session."""
        # Ensure we're authenticated
        if not self.auth.login(interactive=self.interactive):
            logger.error("EZproxy authentication failed.")
            return paper

        paper.source = "ezproxy"

        try:
            resp = self.auth.fetch(url)
            resp.raise_for_status()
        except requests.RequestException as e:
            logger.error("Failed to fetch via EZproxy: %s", e)
            return paper

        content_type = resp.headers.get("content-type", "").lower()

        # If response is PDF directly
        if "pdf" in content_type:
            self._accept_pdf(paper, resp.content, url)
            return paper

        # HTML response - extract content
        # Use the un-proxied URL so publisher adapters/heuristics match
        real_url = self._unproxy_url(resp.url)
        if _wrong_article(resp.text, paper):
            return paper
        extracted = html_extractor.extract(resp.text, real_url)
        self._apply_extracted(paper, extracted)

        # Some publishers (notably ScienceDirect) gate the article body behind
        # a JavaScript anti-bot challenge that plain requests cannot pass — the
        # served HTML is only an abstract/preview, which can still exceed the
        # length threshold. So for these hosts we ALWAYS re-fetch with a headless
        # browser (which executes the JS) and keep whichever text is longer,
        # unless requests already returned a clearly full body.
        if self._needs_js_render(real_url) and len(paper.full_text or "") < 6000:
            logger.info("JS-gated host (%s): rendering with headless browser...", real_url)
            rendered = self.auth.fetch_rendered(real_url)
            if rendered and not _wrong_article(rendered, paper):
                extracted = html_extractor.extract(rendered, real_url)
                if len(extracted.get("full_text") or "") > len(paper.full_text or ""):
                    self._apply_extracted(paper, extracted)
                    logger.info(
                        "Headless render improved full text to %d chars",
                        len(paper.full_text or ""),
                    )

        # Always try to find and download PDF for local storage
        pdf_url = self._find_pdf_link(resp.text, real_url)
        if pdf_url:
            logger.info("Found PDF link in HTML, downloading: %s", pdf_url)
            self._rate_limit()
            try:
                pdf_resp = self.auth.fetch(pdf_url)
                pdf_resp.raise_for_status()
                ct = pdf_resp.headers.get("content-type", "").lower()
                if "pdf" in ct and len(pdf_resp.content) > 10000:
                    self._accept_pdf(paper, pdf_resp.content, url)
            except requests.RequestException as e:
                logger.warning("Failed to download PDF: %s", e)

        return paper

    def _apply_extracted(self, paper: Paper, extracted: dict):
        """Apply extracted content to a Paper object."""
        paper.title = paper.title or extracted.get("title", "")
        paper.authors = paper.authors or extracted.get("authors", [])
        paper.abstract = paper.abstract or extracted.get("abstract", "")
        paper.preview = extracted.get("preview") or paper.preview
        paper.full_text = extracted.get("full_text", "")
        paper.figures = extracted.get("figures", [])
        paper.references = extracted.get("references", [])

    def _find_pdf_link(self, html: str, base_url: str) -> str | None:
        """Prefer article metadata, then PDF controls, then known publisher paths."""
        soup = BeautifulSoup(html, "lxml")
        parsed = urlparse(base_url)
        base = f"{parsed.scheme}://{parsed.netloc}"
        hostname = parsed.netloc.lower()

        # Strategy 1: <meta name="citation_pdf_url">
        meta_pdf = soup.find("meta", attrs={"name": "citation_pdf_url"})
        if meta_pdf and meta_pdf.get("content"):
            pdf_url = meta_pdf["content"]
            logger.info("Found PDF URL in <meta citation_pdf_url>: %s", pdf_url)
            return urljoin(base_url, pdf_url)
        if self.config.institution == "nju":
            # No guessing publisher endpoints or following unrelated PDF anchors.
            return None

        # Strategy 2: Common <a> tag patterns
        for section in soup.select(
            "#references, #bibliography, .ref-list, .references, [role='doc-bibliography'], "
            "#supplementary-material, .supplementary-material, .supplementary, .related-articles"
        ):
            section.extract()
        for a in soup.find_all("a", href=True):
            href = a["href"]
            text = a.get_text(strip=True).lower()
            classes = " ".join(a.get("class", [])).lower()
            label = " ".join((text, classes, href, a.get("aria-label", ""), a.get("title", "")))
            if re.search(r"supplement|supporting[\s_-]*(?:info|material|data)|appendix|/suppl/|/suppl_file/", label, re.I):
                continue

            if ("pdf" in text or "pdf" in classes or href.endswith(".pdf")
                    or any(p in href for p in ("/doi/pdf/", "/doi/pdfdirect/", "/doi/epdf/"))):
                return urljoin(base_url, href)

        # Strategy 3: Construct from known publisher URL patterns
        path = parsed.path
        if "pubs.acs.org" in hostname and "/doi/" in path and "/pdf/" not in path:
            # /doi/10.1021/xxx → /doi/pdf/10.1021/xxx
            doi_part = path.split("/doi/")[-1]
            if doi_part:
                return f"{base}/doi/pdf/{doi_part}"

        if "onlinelibrary.wiley.com" in hostname and "/doi/" in path and "/pdfdirect/" not in path:
            doi_part = path.split("/doi/")[-1]
            if doi_part:
                return f"{base}/doi/pdfdirect/{doi_part}"

        if "pubs.rsc.org" in hostname and "/articlelanding/" in path:
            return base_url.replace("/articlelanding/", "/articlepdf/")

        if "sciencedirect" in hostname and "/pii/" in path and "/pdfft" not in path:
            m = re.search(r"/pii/([A-Za-z0-9()\-]+)", path)
            if m:
                return f"{base}/science/article/pii/{m.group(1)}/pdfft?isDTMRedir=true&download=true"

        if "tandfonline.com" in hostname and "/doi/" in path and "/pdf/" not in path:
            # /doi/full/10.xxx → /doi/pdf/10.xxx
            doi_part = re.sub(r"/doi/(?:full|abs)/", "/doi/pdf/", path)
            if doi_part != path:
                return f"{base}{doi_part}"

        return None

    # Hosts whose article body is rendered client-side behind a JS challenge,
    # so a headless-browser render is needed to get the full text.
    _JS_RENDER_HOSTS = ("sciencedirect.com", "linkinghub.elsevier.com")

    def _needs_js_render(self, url: str) -> bool:
        host = urlparse(url).netloc.lower()
        return any(h in host for h in self._JS_RENDER_HOSTS)

    def _unproxy_url(self, url: str) -> str:
        """Convert an EZproxy-rewritten URL back to the original publisher URL.

        EZproxy rewrites hostnames: www.sciencedirect.com becomes
        www-sciencedirect-com.eproxy.lib.hku.hk (dots → hyphens, original
        hyphens → double hyphens). Adapters and PDF-link heuristics match on
        the real hostname, so decode before passing URLs to them.
        """
        parsed = urlparse(url)
        host = parsed.netloc
        suffix = "." + EZPROXY_DOMAIN
        if not host.endswith(suffix):
            return url
        encoded = host[: -len(suffix)]
        real_host = (
            encoded.replace("--", "\x00").replace("-", ".").replace("\x00", "-")
        )
        return urlunparse(parsed._replace(scheme="https", netloc=real_host))

    def _extract_pdf_redirect(self, html: str) -> str | None:
        """Find the real PDF URL inside an intermediate redirect page.

        ScienceDirect's /pdfft endpoint returns a stub page pointing at
        pdf.sciencedirectassets.com via a link, meta refresh, or JS redirect.
        """
        # Direct link to the PDF asset host
        m = re.search(r'https://pdf\.sciencedirectassets\.com/[^"\'<>\s]+', html)
        if m:
            return m.group(0).replace("&amp;", "&")

        soup = BeautifulSoup(html, "lxml")

        # Meta refresh: <meta http-equiv="refresh" content="0; url='...'">
        meta = soup.find("meta", attrs={"http-equiv": re.compile("refresh", re.I)})
        if meta and meta.get("content"):
            m = re.search(r"url\s*=\s*['\"]?([^'\">\s]+)", meta["content"], re.I)
            if m:
                return m.group(1)

        # JS redirect: window.location = "..."
        m = re.search(r"window\.location(?:\.href)?\s*=\s*['\"]([^'\"]+)['\"]", html)
        if m:
            return m.group(1)

        return None

    def _normalize_publisher_url(self, url: str) -> str:
        """Rewrite known redirect-stub URLs to the real article page.

        Elsevier DOIs resolve to linkinghub.elsevier.com, which is a tiny
        meta-refresh page that requests cannot follow. The PII in its path
        maps directly to the ScienceDirect article URL.
        """
        m = re.search(r"linkinghub\.elsevier\.com/retrieve/pii/([A-Za-z0-9()\-]+)", url)
        if m:
            sd_url = f"https://www.sciencedirect.com/science/article/pii/{m.group(1)}"
            logger.info("Rewrote linkinghub URL to ScienceDirect: %s", sd_url)
            return sd_url
        return url

    def _parse_doi(self, identifier: str) -> str | None:
        """Extract DOI from identifier."""
        identifier = identifier.strip()

        # Direct DOI
        if DOI_PATTERN.match(identifier):
            return identifier

        # Ignore resolver tracking parameters and fragments.
        parsed = urlsplit(identifier)
        if parsed.hostname in DOI_HOSTS:
            doi = unquote(parsed.path.lstrip("/"))
            return doi if DOI_PATTERN.fullmatch(doi) else None

        # A login redirect or token in a query is not an article identifier.
        path = unquote(parsed.path) if parsed.hostname else identifier
        doi_match = re.search(r"(10\.\d{4,9}/[^\s&?#]+)", path)
        if doi_match:
            return doi_match.group(1)

        return None

    def _parse_url(self, identifier: str) -> str | None:
        """Keep article URLs, but resolve DOI links through the DOI pipeline."""
        identifier = identifier.strip()
        parsed = urlsplit(identifier)
        if (parsed.scheme in {"http", "https"} and parsed.hostname
                and parsed.hostname not in DOI_HOSTS):
            return identifier
        return None

    def _resolve_doi(self, doi: str) -> str | None:
        """Find a publisher URL even when a server rejects HEAD requests."""
        url = "https://doi.org/" + quote(doi, safe="/:;()")
        options = {
            "allow_redirects": True,
            "timeout": 10,
            "headers": {"User-Agent": "paper-fetcher/0.1"},
        }

        def publisher_url(resp: requests.Response) -> str | None:
            # A gated publisher still gives us the URL needed for EZproxy.
            if 200 <= resp.status_code < 300 or resp.status_code in (401, 403, 405):
                return self._parse_url(resp.url)
            return None

        try:
            resp = requests.head(url, **options)
            target = publisher_url(resp)
            if target or resp.status_code in (404, 410, 429):
                return target
        except requests.RequestException as e:
            logger.debug("HEAD failed for %s: %s", doi, e)

        try:
            # Follow redirects without downloading the article or PDF.
            with requests.get(url, stream=True, **options) as resp:
                return publisher_url(resp)
        except requests.RequestException as e:
            logger.warning("Failed to resolve DOI %s: %s", doi, e)
        return None

    def _rate_limit(self):
        """Apply rate limiting between requests."""
        elapsed = time.time() - self._last_request_time
        delay = random.uniform(self.config.request_delay_min, self.config.request_delay_max)
        if elapsed < delay:
            sleep_time = delay - elapsed
            logger.debug("Rate limiting: sleeping %.1fs", sleep_time)
            time.sleep(sleep_time)
        self._last_request_time = time.time()

    def _save_pdf(self, doi: str, pdf_bytes: bytes, *, url: str = "") -> Path | None:
        """Save PDF to output directory."""
        if doi:
            # Preserve the usual 10.xxxx_suffix name, escaping any further slashes.
            safe_name = quote(doi.replace("/", "_", 1), safe="")
            if len(safe_name) > 220:
                safe_name = "doi-" + hashlib.sha256(doi.encode()).hexdigest()
        else:
            # Keep query strings out of filenames while distinguishing article URLs.
            safe_name = "url-" + hashlib.sha256(url.encode() or pdf_bytes).hexdigest()[:24]
        pdf_path = Path(self.config.output_dir) / f"{safe_name}.pdf"
        try:
            pdf_path.parent.mkdir(parents=True, exist_ok=True)
            pdf_path.write_bytes(pdf_bytes)
            logger.info("Saved PDF to %s", pdf_path)
            return pdf_path
        except OSError as e:
            logger.error("Failed to save PDF: %s", e)
            return None

    def _cache_key(self, doi: str) -> Path:
        """Get cache file path for a DOI."""
        h = hashlib.md5(doi.encode()).hexdigest()
        return Path(self.config.cache_dir) / f"{h}.json"

    def _load_cache(self, doi: str) -> Paper | None:
        """Load a cached paper result."""
        paper = self._read_cache_entry(self._cache_key(doi))
        return paper if paper and paper.doi == doi else None

    def _read_cache_entry(self, path: Path) -> Paper | None:
        """Only recognize regular files whose name matches the stored DOI."""
        if path.is_symlink() or not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("full_text"), str):
                return None
            doi = data.get("doi")
            if not isinstance(doi, str) or not doi or self._cache_key(doi) != path:
                return None
            return Paper.from_json(data)
        except (ValueError, OSError) as e:
            logger.warning("Failed to load cache file %s: %s", path, e)
            return None

    def _save_cache(self, paper: Paper):
        """Save paper result to cache.

        Only caches results with meaningful full text (>= MIN_FULLTEXT_LEN chars)
        to avoid caching abstract-only failures.
        """
        if not paper.doi:
            return
        if not _has_full_text(paper):
            logger.info(
                "Skipping cache save for %s: full_text too short (%d chars)",
                paper.doi, len(paper.full_text or ""),
            )
            return
        path = self._cache_key(paper.doi)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(paper.to_json(), encoding="utf-8")
            logger.info("Cached result for %s (%d chars)", paper.doi, len(paper.full_text or ""))
        except OSError as e:
            logger.warning("Failed to save cache for %s: %s", paper.doi, e)

    def clear_cache(self):
        """Clear all cached results."""
        cache_dir = Path(self.config.cache_dir)
        for path in cache_dir.glob("*.json"):
            if re.fullmatch(r"[0-9a-f]{32}", path.stem) and self._read_cache_entry(path):
                path.unlink()
        logger.info("Cache cleared.")

    def close(self):
        """Clean up resources."""
        if self._auth:
            self._auth.close()
