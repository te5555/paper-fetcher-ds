"""EZproxy authentication management using Selenium."""

import json
import logging
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import requests
from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from webdriver_manager.chrome import ChromeDriverManager

from .config import Config

logger = logging.getLogger(__name__)

# URL used to test if EZproxy session is valid
TEST_URL = "https://www.nature.com"
EZPROXY_DOMAIN = "eproxy.lib.hku.hk"


class EZProxyAuth:
    """Manages EZproxy authentication via Selenium and cookie persistence."""

    def __init__(self, config: Config | None = None):
        self.config = config or Config()
        self.proxy_domain = urlsplit(self.config.proxy_base).hostname or EZPROXY_DOMAIN
        self.config.ensure_dirs()
        self._session: requests.Session | None = None
        self._driver: webdriver.Chrome | None = None
        # Headless driver used to render JS-gated pages (e.g. ScienceDirect's
        # anti-bot challenge). Separate from the login driver and reused across
        # fetches once seeded with the saved EZproxy cookies.
        self._render_driver: webdriver.Chrome | None = None
        self._render_cookies_seeded = False
        # Set True when a login was needed but skipped/failed in non-interactive
        # mode (e.g. MCP server). Lets callers surface a "please log in" message
        # instead of silently returning empty results.
        self.session_expired = False

    @property
    def session(self) -> requests.Session:
        """Get an authenticated requests session."""
        if self._session is None:
            self._session = requests.Session()
            self._session.headers.update({
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                )
            })
        return self._session

    def login(self, force: bool = False, interactive: bool = True) -> bool:
        """Ensure we have a valid EZproxy session.

        If cookies exist and are valid, reuses them.
        Otherwise opens a browser for manual login (interactive mode only).

        Args:
            force: If True, ignore saved cookies and force re-login.
            interactive: If False, never open a browser. When cookies are
                missing/expired, set session_expired and return False so the
                caller can ask the user to run `paper-fetcher login` instead
                of blocking on a browser (used by the MCP server).

        Returns:
            True if authentication succeeded.
        """
        if not force and self._try_load_cookies():
            logger.info("Loaded saved cookies - session is valid.")
            self.session_expired = False
            return True

        if not interactive:
            logger.warning(
                "EZproxy session missing/expired and running non-interactively "
                "- skipping browser login."
            )
            self.session_expired = True
            return False

        logger.info("No valid session found. Opening browser for login...")
        ok = self._browser_login()
        self.session_expired = not ok
        return ok

    def _proxy_cookies(self, cookies: list) -> list[dict]:
        """Apply the same scope and expiry checks to browser and saved cookies."""
        if not isinstance(cookies, list):
            return []
        valid = []
        for cookie in cookies:
            if not isinstance(cookie, dict):
                continue
            if not all(isinstance(cookie.get(k), str) for k in ("name", "value", "domain")):
                continue
            domain = cookie["domain"].lower().lstrip(".")
            if domain != self.proxy_domain and not domain.endswith("." + self.proxy_domain):
                continue
            expiry = cookie.get("expiry")
            if expiry is not None and (not isinstance(expiry, (int, float)) or expiry <= time.time()):
                continue
            if cookie["name"] and isinstance(cookie.get("path", "/"), str):
                valid.append(cookie)
        return valid

    def _read_cookies(self) -> list[dict]:
        cookie_path = Path(self.config.cookie_path)
        try:
            return self._proxy_cookies(json.loads(cookie_path.read_text(encoding="utf-8")))
        except FileNotFoundError:
            return []
        except (ValueError, OSError) as e:
            logger.warning("Failed to read cookies: %s", e)
            return []

    def _set_session_cookies(self, cookies: list[dict]) -> None:
        self.session.cookies.clear()
        for cookie in cookies:
            self.session.cookies.set(
                cookie["name"],
                cookie["value"],
                domain=cookie["domain"],
                expires=cookie.get("expiry"),
                secure=True,
                path=cookie.get("path", "/"),
            )

    def _try_load_cookies(self) -> bool:
        """Try to load cookies from file and validate them."""
        cookies = self._read_cookies()
        if not cookies:
            return False
        self._set_session_cookies(cookies)
        return self._validate_session()

    def _is_test_page(self, url: str) -> bool:
        """An identity provider on another proxy subdomain is not the test site."""
        page = urlsplit(url)
        target = urlsplit(TEST_URL).hostname or ""
        host = page.hostname or ""
        suffix = "." + self.proxy_domain
        if page.scheme != "https" or not host.endswith(suffix):
            return False
        aliases = {target, target.removeprefix("www.")}
        aliases.update(name.replace(".", "-") for name in tuple(aliases))
        return "login" not in page.path.lower() and host.removesuffix(suffix) in aliases

    def _validate_session(self) -> bool:
        """Check if the current session can access proxied content."""
        proxy_url = self.config.proxy_base + TEST_URL
        try:
            resp = self.session.get(proxy_url, timeout=15, allow_redirects=True)
            return resp.ok and self._is_test_page(resp.url)
        except requests.RequestException as e:
            logger.warning("Session validation failed: %s", e)
        return False

    def _browser_login(self) -> bool:
        """Open Chrome for manual EZproxy login."""
        options = Options()
        # Don't use --user-data-dir to avoid conflicts with running Chrome
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")

        try:
            service = Service(ChromeDriverManager().install())
            self._driver = webdriver.Chrome(service=service, options=options)
        except Exception as e:
            logger.error("Failed to start Chrome: %s", e)
            logger.error(
                "Make sure Chrome is installed and no other ChromeDriver "
                "instances are running. ChromeDriver is downloaded automatically."
            )
            return False

        try:
            self._driver.get(self.config.proxy_base + TEST_URL)
            print("Please log in to HKU EZproxy in the browser window.")
            for _ in range(0, 600, 3):
                time.sleep(3)
                if self._is_test_page(self._driver.current_url):
                    if not self._save_browser_cookies():
                        logger.warning("The browser session could not be reused by the fetcher.")
                        return False
                    print("HKU proxy session validated and saved locally.")
                    return True
            print("Login timed out after 10 minutes.")
            return False
        except WebDriverException:
            logger.warning("Browser connection lost.")
            return False
        except OSError:
            logger.error("Could not save the EZproxy session locally.")
            return False
        finally:
            self._close_browser()

    def _save_browser_cookies(self) -> bool:
        """Only persist a browser session that the HTTP client can reuse."""
        if not self._driver:
            return False
        cookies = self._proxy_cookies(self._driver.get_cookies())
        if not cookies:
            return False
        self._set_session_cookies(cookies)
        if not self._validate_session():
            return False
        cookie_path = Path(self.config.cookie_path)
        # Create a private file, then replace the previous session atomically.
        with tempfile.TemporaryDirectory(dir=cookie_path.parent) as tmp:
            staged = Path(tmp) / "cookies.json"
            staged.touch(mode=0o600)
            staged.write_text(json.dumps(cookies, indent=2, ensure_ascii=False), encoding="utf-8")
            staged.replace(cookie_path)
        logger.info("Saved %d cookies to %s", len(cookies), cookie_path)
        return True

    def _close_browser(self):
        """Close the Selenium browser."""
        if self._driver:
            try:
                self._driver.quit()
            except Exception:
                pass
            self._driver = None

    def get_proxied_url(self, url: str) -> str:
        """Convert a regular URL to an EZproxy URL."""
        host = urlsplit(url).hostname or ""
        if host == self.proxy_domain or host.endswith("." + self.proxy_domain):
            return url  # Already proxied
        return self.config.proxy_base + url

    def fetch(self, url: str, **kwargs) -> requests.Response:
        """Fetch a URL through the authenticated session.

        Automatically converts to EZproxy URL if needed.
        """
        proxied = self.get_proxied_url(url)
        kwargs.setdefault("timeout", 30)
        kwargs.setdefault("allow_redirects", True)
        response = self.session.get(proxied, **kwargs)
        # Sessions can expire between validation and the actual article request.
        final = urlsplit(response.url)
        gateway = urlsplit(self.config.proxy_base)
        if final.hostname == self.proxy_domain and final.path.rstrip("/") == gateway.path.rstrip("/"):
            self.session_expired = True
            raise requests.HTTPError("EZproxy redirected to login.", response=response)
        return response

    # ── JS-rendered fetch (for anti-bot-gated publishers like ScienceDirect) ──

    def _get_render_driver(self) -> "webdriver.Chrome | None":
        """Lazily create a headless Chrome for rendering JS-gated pages."""
        if self._render_driver is not None:
            return self._render_driver

        options = Options()
        options.add_argument("--headless=new")
        options.add_argument("--no-first-run")
        options.add_argument("--no-default-browser-check")
        options.add_argument("--window-size=1280,1696")
        options.add_argument(
            "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )

        try:
            service = Service(ChromeDriverManager().install())
            self._render_driver = webdriver.Chrome(service=service, options=options)
            self._render_driver.set_page_load_timeout(60)
        except Exception as e:
            logger.error("Failed to start headless render browser: %s", e)
            return None
        return self._render_driver

    def _seed_render_cookies(self, driver) -> None:
        """Load saved EZproxy cookies into the render browser.

        Uses the Chrome DevTools Protocol (Network.setCookie) which can set a
        cookie for any domain without first navigating there. This matters
        because hitting an EZproxy URL without a session redirects to the login
        host, so Selenium's add_cookie (which requires being on the cookie's
        domain) would attach cookies to the wrong domain and fail to auth.
        """
        cookies = self._read_cookies()
        if not cookies:
            return

        try:
            driver.execute_cdp_cmd("Network.enable", {})
        except Exception:
            pass

        seeded = 0
        for c in cookies:
            params = {
                "name": c["name"],
                "value": c["value"],
                "domain": c["domain"],
                "path": c.get("path", "/"),
                "secure": True,
            }
            try:
                driver.execute_cdp_cmd("Network.setCookie", params)
                seeded += 1
            except Exception as e:
                logger.debug("CDP setCookie failed for %s: %s", c.get("name"), e)
        logger.info("Seeded %d/%d cookies into render browser via CDP", seeded, len(cookies))
        self._render_cookies_seeded = True

    def fetch_rendered(
        self,
        url: str,
        max_wait: float = 25.0,
        ready_selector: str = "div#body",
    ) -> str | None:
        """Fetch a URL's fully rendered HTML via headless Chrome.

        Used for publishers that gate content behind a JavaScript challenge
        (e.g. ScienceDirect) which plain requests cannot pass. Reuses the
        saved EZproxy session cookies.

        Polls until the article body (ready_selector) appears or max_wait is
        reached — a fixed sleep is unreliable because the anti-bot challenge
        takes a variable amount of time to resolve before the body renders.

        Returns the page source after JS execution, or None on failure.
        """
        driver = self._get_render_driver()
        if driver is None:
            return None

        if not self._render_cookies_seeded:
            self._seed_render_cookies(driver)

        proxied = self.get_proxied_url(url)
        try:
            logger.info("Rendering page via headless browser: %s", proxied)
            driver.get(proxied)

            deadline = time.time() + max_wait
            while time.time() < deadline:
                try:
                    found = driver.find_elements(By.CSS_SELECTOR, ready_selector)
                    if found and len((found[0].text or "")) > 2000:
                        logger.info("Article body rendered after challenge resolved.")
                        break
                except Exception:
                    pass
                time.sleep(1.0)
            else:
                logger.warning(
                    "Render timed out waiting for %s (returning whatever loaded).",
                    ready_selector,
                )
            return driver.page_source
        except Exception as e:
            logger.warning("Headless render failed for %s: %s", url, e)
            return None

    def close(self):
        """Clean up resources."""
        self._close_browser()
        if self._render_driver:
            try:
                self._render_driver.quit()
            except Exception:
                pass
            self._render_driver = None
        if self._session:
            self._session.close()
            self._session = None
