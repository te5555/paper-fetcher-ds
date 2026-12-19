"""Offline checks for publisher pages that do not expose a full article."""

import unittest

from paper_fetcher.extractors import html_extractor


class HtmlExtractionTests(unittest.TestCase):
    def test_long_abstract_is_metadata_even_in_a_body_container(self):
        abstract = ("We compared two approaches in a controlled study. " * 30).strip()
        pages = {
            "example.org": '<article><div class="abstract">{}</div></article>',
            "www.sciencedirect.com": '<article><div class="abstract">{}</div></article>',
            "www.nature.com": '<div class="c-article-body"><div id="Abs1-content">{}</div></div>',
            "pubs.acs.org": '<article><div id="abstractBox">{}</div></article>',
            "onlinelibrary.wiley.com": '<article class="article__body"><div id="abstract">{}</div></article>',
        }
        for host, template in pages.items():
            with self.subTest(host=host):
                result = html_extractor.extract(template.format(abstract), f"https://{host}/")
                self.assertEqual(result["abstract"], abstract)
                self.assertFalse(result["full_text"])

    def test_section_preview_and_subscription_notice_are_not_body(self):
        teaser = ("The sample included 15 participants. " * 40).strip()
        html = f"""<article>
            <div class="abstract">Short summary.</div>
            <section class="article-preview">{teaser}</section>
            <div class="paywall">Subscribe to access this paper.</div>
        </article>"""
        for host in ("example.org", "www.sciencedirect.com"):
            with self.subTest(host=host):
                result = html_extractor.extract(html, f"https://{host}/")
                self.assertFalse(result["full_text"])
                self.assertEqual(result["preview"], teaser)
                self.assertEqual(result["abstract"], "Short summary.")

    def test_login_page_with_long_instructions_has_no_body(self):
        html = f"""<main><h1>Institutional login</h1>
            <div>{"Enter your library account details. " * 35}</div>
            <form><input type="password"></form></main>"""
        self.assertFalse(html_extractor.extract(html)["full_text"])

    def test_abstract_with_references_does_not_turn_into_an_article(self):
        citations = [f"Author {i} et al. A bibliographic entry." for i in range(30)]
        entries = "".join(f"<li>{citation}</li>" for citation in citations)
        html = f"""<article>
            <div class="abstract">Abstract only.</div>
            <section id="bibliography"><ol>{entries}</ol></section>
        </article>"""
        for host in ("example.org", "www.sciencedirect.com"):
            with self.subTest(host=host):
                result = html_extractor.extract(html, f"https://{host}/")
                self.assertFalse(result["full_text"])
                self.assertEqual(result["references"], citations)

    def test_real_body_survives_login_widget_and_access_related_words(self):
        body = ("We studied how readers respond to a paywall and a login prompt. " * 25).strip()
        html = f"""<main><form><input type="password"></form>
            <article><div class="abstract">Overview.</div>
            <div id="body">{body}</div></article></main>"""
        for host in ("example.org", "www.sciencedirect.com"):
            with self.subTest(host=host):
                result = html_extractor.extract(html, f"https://{host}/")
                self.assertEqual(result["full_text"], body)
                self.assertEqual(result["abstract"], "Overview.")

    def test_page_wide_form_does_not_hide_article(self):
        body = ("The result persisted in the sensitivity analysis. " * 30).strip()
        html = f"""<form><input type="password">
            <article><div id="body">{body}</div></article></form>"""
        self.assertEqual(html_extractor.extract(html)["full_text"], body)

    def test_publisher_body_containers_survive_a_login_widget(self):
        body = ("The study was conducted at three sites. " * 30).strip()
        pages = {
            "www.sciencedirect.com": '<div class="Body">{}</div>',
            "pubs.acs.org": '<div id="article-body">{}</div>',
            "onlinelibrary.wiley.com": '<div class="article-body-section">{}</div>',
            "www.nature.com": '<section data-title="Methods">'
                              '<div class="c-article-section__content">{}</div></section>',
        }
        for host, template in pages.items():
            with self.subTest(host=host):
                html = '<form><input type="password"></form>' + template.format(body)
                result = html_extractor.extract(html, f"https://{host}/")
                self.assertIn(body, result["full_text"])

    def test_abstract_heading_alone_identifies_a_summary(self):
        abstract = ("This is an abstract. " * 80).strip()
        pages = {
            "example.org": "<article><section>{}</section></article>",
            "pubs.acs.org": '<div class="article_content"><div class="NLM_sec">{}</div></div>',
        }
        for host, template in pages.items():
            with self.subTest(host=host):
                html = template.format(f"<h2>Abstract</h2><p>{abstract}</p>")
                result = html_extractor.extract(html, f"https://{host}/")
                self.assertFalse(result["full_text"])
                self.assertEqual(result["abstract"], abstract)

    def test_only_the_standalone_abstract_section_is_removed(self):
        body = ("These are the results of the study. " * 35).strip()
        html = f"""<article><section><h2>Abstract</h2><p>Summary.</p></section>
            <section><h2>Abstract reasoning</h2><p>{body}</p></section></article>"""
        result = html_extractor.extract(html)
        self.assertEqual(result["abstract"], "Summary.")
        self.assertIn(body, result["full_text"])
        self.assertNotIn("Summary.", result["full_text"])

    def test_sciencedirect_title_is_not_a_preview(self):
        html = """<article><h1><span class="title-text">Example Study</span></h1>
            <div class="abstract">Summary.</div></article>"""
        result = html_extractor.extract(html, "https://www.sciencedirect.com/")
        self.assertEqual(result["title"], "Example Study")
        self.assertFalse(result["full_text"])
        self.assertFalse(result["preview"])

    def test_access_and_challenge_pages_are_not_paper_previews(self):
        instructions = "Please contact the site administrator for assistance. " * 30
        for heading in ("Access denied", "Verify you are human", "Institutional login"):
            with self.subTest(heading=heading):
                html = f"<main><h1>{heading}</h1><div>{instructions}</div></main>"
                result = html_extractor.extract(html)
                self.assertFalse(result["full_text"])
                self.assertFalse(result["preview"])

    def test_preview_notice_without_a_preview_class(self):
        fragment = ("We recruited participants from the community. " * 40).strip()
        for notice in (
            "<h2>Article preview</h2>",
            "<p>This is a preview of subscription content.</p>",
            "<p>This is a preview of subscription content, log in to check access.</p>",
        ):
            with self.subTest(notice=notice):
                html = f"<article>{notice}<p>{fragment}</p></article>"
                result = html_extractor.extract(html)
                self.assertFalse(result["full_text"])
                self.assertIn(fragment, result["preview"])

    def test_unwrapped_abstract_and_contents_are_not_a_body(self):
        abstract = ("We found a small but significant effect. " * 35).strip()
        items = "".join(f"<li><a href='#{i}'>Chapter {i}: Results</a></li>" for i in range(80))
        html = f"""<article><h2>Abstract</h2><p>{abstract}</p>
            <h2>Table of contents</h2><ol>{items}</ol></article>"""
        result = html_extractor.extract(html)
        self.assertEqual(result["abstract"], abstract)
        self.assertFalse(result["full_text"])

    def test_full_article_after_abstract_and_contents_survives(self):
        body = ("We asked subjects to respond to the phrase 'Verify you are human'. " * 25).strip()
        html = f"""<article><h2>Abstract</h2><p>Summary.</p>
            <div class="toc"><a href="#methods">Methods link</a></div>
            <h2 id="methods">Methods</h2><p>{body}</p></article>"""
        result = html_extractor.extract(html)
        self.assertIn(body, result["full_text"])
        self.assertNotIn("Methods link", result["full_text"])
        self.assertEqual(result["abstract"], "Summary.")

    def test_body_after_a_list_or_a_new_heading_is_retained(self):
        body = ("We evaluated the method with an independent cohort. " * 25).strip()
        for prefix in (
            "<h2>Table of contents</h2><ul><li>Results</li></ul>",
            "<h2>Abstract</h2><p>Summary.</p><h2>Results</h2>",
        ):
            with self.subTest(prefix=prefix):
                html = f"<article><section>{prefix}<p>{body}</p></section></article>"
                self.assertIn(body, html_extractor.extract(html)["full_text"])

    def test_long_unlabelled_landing_page_is_not_a_complete_article(self):
        promotion = "Browse related studies and subscription options. " * 35
        html = f"<main><div>{promotion}</div></main>"
        self.assertFalse(html_extractor.extract(html)["full_text"])

    def test_research_headings_are_evidence_without_a_named_article_container(self):
        methods = ("We repeated the experiment using new instruments. " * 30).strip()
        html = f"<main><h2>Methods</h2><p>{methods}</p><h2>Results</h2><p>Consistent.</p></main>"
        self.assertIn(methods, html_extractor.extract(html)["full_text"])
