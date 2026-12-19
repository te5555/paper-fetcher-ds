"""Exercise the EZproxy workflow with synthetic cookies and no network or browser."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import requests

from paper_fetcher import Config, PaperFetcher
from paper_fetcher.auth import TEST_URL


PROXY = "https://proxy.example.test/login?url="
VALIDATED = "https://www-nature-com.proxy.example.test/"
ARTICLE = "https://journal.example.test/article/10.1234/demo"
COOKIE = {"name": "example", "value": "synthetic", "domain": ".proxy.example.test"}


def page(url, html=""):
    response = requests.Response()
    response.status_code = 200
    response.url = url
    response.headers["Content-Type"] = "text/html"
    response._content = html.encode()
    return response


class ProxyAccessTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        with (
            patch("paper_fetcher.config.DEFAULT_BASE_DIR", Path(tmp.name)),
            patch.dict(os.environ, PAPER_FETCHER_OPEN_ACCESS_ONLY="0"),
        ):
            self.config = Config(proxy_base=PROXY, request_delay_min=0, request_delay_max=0)
        self.cookies = Path(self.config.cookie_path)
        self.fetcher = PaperFetcher(self.config, interactive=False)
        self.addCleanup(self.fetcher.close)
        self.auth = self.fetcher.auth
        self.auth.session.trust_env = False
        network = patch("requests.Session.send", side_effect=AssertionError("Unexpected HTTP"))
        self.send = network.start()
        self.addCleanup(network.stop)
        manager = patch("paper_fetcher.auth.ChromeDriverManager")
        self.manager = manager.start()
        self.addCleanup(manager.stop)

    def browser_login(self, driver, *urls):
        pages = iter(urls)

        def advance(_seconds):
            driver.current_url = next(pages)

        with (
            patch("paper_fetcher.auth.Service"),
            patch("paper_fetcher.auth.webdriver.Chrome", return_value=driver),
            patch("paper_fetcher.auth.time.sleep", side_effect=advance),
            patch("builtins.print"),
        ):
            return self.auth.login(force=True)

    def test_browser_waits_for_proxied_target_and_saves_only_proxy_cookies(self):
        driver = Mock()
        driver.get_cookies.return_value = [
            COOKIE,
            dict(COOKIE, name="idp", domain="login.example.test"),
            dict(COOKIE, name="other", domain="notproxy.example.test"),
            dict(COOKIE, name="expired", expiry=1),
        ]
        self.send.side_effect = [page(VALIDATED)]
        self.assertTrue(self.browser_login(driver, "https://sso.proxy.example.test/authorize", VALIDATED))
        self.assertEqual(driver.current_url, VALIDATED)
        self.assertEqual(json.loads(self.cookies.read_text()), [COOKIE])
        if os.name == "posix":
            self.assertEqual(self.cookies.stat().st_mode & 0o077, 0)

    def test_browser_landing_page_without_reusable_session_is_not_saved(self):
        driver = Mock()
        driver.get_cookies.return_value = [COOKIE]
        self.send.side_effect = [page("https://sso.proxy.example.test/authorize")]
        self.assertFalse(self.browser_login(driver, VALIDATED))
        self.assertFalse(self.cookies.exists())

    def test_failed_cookie_update_preserves_old_session_without_temporary_copies(self):
        driver = Mock()
        driver.get_cookies.return_value = [COOKIE]
        self.cookies.write_text("[]")
        before = set(self.cookies.parent.iterdir())
        self.send.side_effect = [page(VALIDATED)]
        with patch.object(Path, "replace", side_effect=OSError("write failed")):
            self.assertFalse(self.browser_login(driver, VALIDATED))
        self.assertEqual(self.cookies.read_text(), "[]")
        self.assertEqual(set(self.cookies.parent.iterdir()), before)

    def test_fetch_with_saved_session_reaches_article_with_proxy_cookie(self):
        self.cookies.write_text(json.dumps([
            COOKIE,
            dict(COOKIE, name="stale", expiry=1),
            dict(COOKIE, name="parent", domain=".example.test"),
        ]))
        body = ("Compressive strength was measured at 28 days. " * 40).strip()

        def serve(request, **kwargs):
            self.assertEqual(request.headers.get("Cookie"), "example=synthetic")
            if request.url == PROXY + TEST_URL:
                return page(VALIDATED)
            self.assertEqual(request.url, PROXY + ARTICLE)
            return page("https://journal-example-test.proxy.example.test/article/10.1234/demo",
                        f"<article><p>{body}</p></article>")

        self.send.side_effect = serve
        paper = self.fetcher.fetch(ARTICLE)
        self.assertEqual(paper.full_text, body)
        self.assertEqual(paper.source, "ezproxy")
        self.assertFalse(self.auth.session_expired)
        self.manager.assert_not_called()

    def test_missing_or_unusable_session_stops_before_http_or_browser(self):
        for data in (None, [], [dict(COOKIE, expiry=1)], [dict(COOKIE, domain="other.test")]):
            with self.subTest(data=data):
                if data is not None:
                    self.cookies.write_text(json.dumps(data))
                paper = self.fetcher.fetch(ARTICLE)
                self.assertFalse(paper.full_text)
                self.assertTrue(self.auth.session_expired)
        self.manager.assert_not_called()

    def test_expired_session_stops_at_identity_provider(self):
        self.cookies.write_text(json.dumps([COOKIE]))
        self.send.side_effect = lambda request, **kw: page("https://sso.proxy.example.test/authorize")
        paper = self.fetcher.fetch(ARTICLE)
        self.assertFalse(paper.full_text)
        self.assertTrue(self.auth.session_expired)
        self.manager.assert_not_called()

    def test_session_expiring_after_validation_does_not_cache_login_page(self):
        self.cookies.write_text(json.dumps([COOKIE]))
        html = "<main>" + "Sign in to your university account. " * 40 + "</main>"
        self.send.side_effect = [page(VALIDATED), page(PROXY + ARTICLE, html)]
        paper = self.fetcher.fetch(ARTICLE)
        self.assertTrue(self.auth.session_expired)
        self.assertFalse(paper.full_text)
        self.assertFalse(list(Path(self.config.cache_dir).iterdir()))
        self.manager.assert_not_called()

    def test_render_browser_only_receives_current_proxy_cookies(self):
        self.cookies.write_text(json.dumps([
            COOKIE,
            dict(COOKIE, name="old", expiry=1),
            dict(COOKIE, name="unrelated", domain="other.test"),
        ]))
        driver = Mock()
        self.auth._seed_render_cookies(driver)
        loaded = [params for (command, params), _ in driver.execute_cdp_cmd.call_args_list
                  if command == "Network.setCookie"]
        self.assertEqual([item["name"] for item in loaded], ["example"])
        self.assertTrue(loaded[0]["secure"])
