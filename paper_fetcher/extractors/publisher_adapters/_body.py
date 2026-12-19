"""Keep metadata and access notices out of publisher body fallbacks."""

from collections.abc import Callable

from bs4 import BeautifulSoup

_ARTICLE = (
    "article, #body, .body, .article-body, .article-content, [itemprop='articleBody'], "
    "div.Body, section.Body, div[id^='body'], .article-text, "
    "#article-body, .article_content, .article-body-section, .article-section__content, "
    ".article__body, .c-article-body, section[data-title] .c-article-section__content"
)
_GATE_TITLES = {
    "access denied", "access restricted", "authentication required", "institutional login",
    "login", "log in", "sign in", "verify you are human", "verify you are a human",
    "just a moment", "security check", "robot check",
}
_RESEARCH_HEADINGS = {
    "materials and methods", "methods", "methodology", "results", "discussion",
    "results and discussion", "conclusion", "conclusions",
}


def extract_article_text(
    soup: BeautifulSoup, abstract: str, extract_body: Callable[[BeautifulSoup], str]
) -> dict[str, str]:
    """Run last, after reading metadata and references from the original DOM."""
    # A sign-in widget alongside a real article is not a login page.
    for password in soup.select('input[type="password"]'):
        if not soup.select_one(_ARTICLE):
            return {"abstract": abstract, "full_text": "", "preview": ""}
        form = password.find_parent("form")
        if form and not form.select_one(_ARTICLE):
            form.extract()

    # Some publishers mark abstracts only with a section heading.
    for heading in soup.select(":is(section, .NLM_sec) > :is(h2, h3, h4):first-child"):
        if (
            heading.get_text(strip=True).casefold() == "abstract"
            and not heading.find_next_sibling(heading.name)
        ):
            section = heading.parent.extract()
            heading.extract()
            abstract = abstract or section.get_text(" ", strip=True)

    for node in soup.select(
        "#abstract, #abstracts, .abstract, .Abstracts, .abstractSection, "
        "[data-title='Abstract'], .c-article-section__content[id*='Abs'], "
        "#Abs1-content, .article__teaser, .article_abstract-content, #abstractBox, "
        ".articleBody_abstractText, .article-section__abstract, .abstract-group, "
        "#bibliography, #references, .references, .ref-list, [data-title='References'], "
        "#Bib1, #references-section, .article_references, "
        "#toc, .toc, #table-of-contents, .table-of-contents, [role='doc-toc'], "
        "#paywall, .paywall, .login-prompt"
    ):
        node.extract()

    previews = []
    for node in soup.select(".article-preview, .section-preview, #section-snippets"):
        # Nested previews are included in their outer container.
        if node.find_parent("html"):
            previews.append(node.extract().get_text(" ", strip=True))

    # Match standalone labels, never keywords in the middle of an article.
    is_preview = False
    has_sections = False
    for node in soup.select("title, h1, h2, h3, h4, p"):
        label = node.get_text(" ", strip=True).casefold().rstrip(".…:!")
        if node.name.startswith("h") and label.lstrip("0123456789. ") in _RESEARCH_HEADINGS:
            has_sections = True
        if node.name in ("title", "h1") and label in _GATE_TITLES:
            return {"abstract": abstract, "full_text": "", "preview": ""}
        if (
            label in ("article preview", "section snippets")
            or label.partition(",")[0] == "this is a preview of subscription content"
        ):
            node.extract()
            is_preview = True
        elif label == "table of contents":
            listing = node.find_next_sibling()
            if listing and listing.name in ("ul", "ol"):
                listing.extract()
            node.extract()
        elif node.name != "p" and label == "abstract":
            # For unwrapped abstracts, take only the following paragraphs.
            parts = []
            for block in node.find_next_siblings():
                if block.name != "p":
                    break
                parts.append(block.extract().get_text(" ", strip=True))
            abstract = abstract or " ".join(parts)
            node.extract()

    body = extract_body(soup)
    # A long generic main/div block alone may be a publisher landing page.
    if body and (is_preview or not (has_sections or soup.select_one(_ARTICLE))):
        previews.append(body)
        body = ""
    return {
        "abstract": abstract,
        "full_text": body,
        "preview": "\n\n".join(previews),
    }
