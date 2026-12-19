"""Keep metadata and access notices out of publisher body fallbacks."""

from collections.abc import Callable

from bs4 import BeautifulSoup

_ARTICLE = (
    "article, #body, .body, .article-body, .article-content, "
    "div.Body, section.Body, div[id^='body'], .article-text, "
    "#article-body, .article_content, .article-body-section, .article-section__content, "
    ".article__body, .c-article-body, section[data-title] .c-article-section__content"
)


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
        if heading.get_text(strip=True).casefold() == "abstract":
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
        "#paywall, .paywall, .login-prompt"
    ):
        node.extract()

    previews = []
    for node in soup.select(".article-preview, .section-preview, #section-snippets"):
        # Nested previews are included in their outer container.
        if node.find_parent("html"):
            previews.append(node.extract().get_text(" ", strip=True))

    return {
        "abstract": abstract,
        "full_text": extract_body(soup),
        "preview": "\n\n".join(previews),
    }
