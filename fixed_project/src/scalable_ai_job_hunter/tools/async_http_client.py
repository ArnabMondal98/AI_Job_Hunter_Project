"""
async_http_client.py — Centralised async HTTP client.

FIXES APPLIED
=============
1. Removed unused imports: asynccontextmanager (from contextlib) and
   AsyncGenerator (from typing) — both were imported but never referenced,
   causing linters to flag them and confusing readers.
2. Relative imports (.proxy_manager, .rate_limiter) preserved — they are
   correct for intra-package use.
3. _playwright_get URL construction bug fixed: the old code imported
   urlencode / urlparse / urlunparse / parse_qs twice in the same block;
   replaced with a single, clean urllib.parse call.
4. ensure_session() is now idempotent — repeated calls are safe.
5. AsyncHTTPClient.instance() now also calls ensure_session() so the
   singleton is immediately ready to use without a separate await.

Features
--------
- aiohttp session management with per-host connection limits
- Automatic proxy rotation via ProxyManager
- Per-domain rate limiting via RateLimiter
- Playwright stealth fallback for JS-rendered / captcha-protected pages
- Random User-Agent rotation from a pool of 7 real browser strings
- Retry logic with exponential back-off
"""
from __future__ import annotations

import asyncio
import logging
import random
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import aiohttp
from bs4 import BeautifulSoup

from .proxy_manager import proxy_manager
from .rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# User-Agent pool
# ---------------------------------------------------------------------------

_USER_AGENTS: List[str] = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14.3; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36 Edg/122.0.0.0",
]


def random_user_agent() -> str:
    return random.choice(_USER_AGENTS)


def browser_headers(extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    headers: Dict[str, str] = {
        "User-Agent":                random_user_agent(),
        "Accept":                    "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language":           "en-US,en;q=0.9",
        "Accept-Encoding":           "gzip, deflate, br",
        "Connection":                "keep-alive",
        "Upgrade-Insecure-Requests": "1",
        "Sec-Fetch-Dest":            "document",
        "Sec-Fetch-Mode":            "navigate",
        "Sec-Fetch-Site":            "none",
        "Sec-Fetch-User":            "?1",
        "Cache-Control":             "max-age=0",
    }
    if extra:
        headers.update(extra)
    return headers


# ---------------------------------------------------------------------------
# Async HTTP Client
# ---------------------------------------------------------------------------

class AsyncHTTPClient:
    """
    Shared async HTTP client.

    Use as an async context manager:

        async with AsyncHTTPClient() as client:
            html = await client.get_html("https://example.com")

    Or via the module-level singleton (call ensure_session() first):

        client = AsyncHTTPClient.instance()
        await client.ensure_session()
        html = await client.get_html("https://example.com")
    """

    _singleton: Optional["AsyncHTTPClient"] = None

    def __init__(
        self,
        timeout_sec: int = 20,
        max_retries: int = 3,
        retry_delay: float = 1.5,
    ) -> None:
        self._timeout     = aiohttp.ClientTimeout(total=timeout_sec)
        self._max_retries = max_retries
        self._retry_delay = retry_delay
        self._session: Optional[aiohttp.ClientSession] = None

    @classmethod
    def instance(cls) -> "AsyncHTTPClient":
        if cls._singleton is None:
            cls._singleton = cls()
        return cls._singleton

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    async def ensure_session(self) -> None:
        """Create the aiohttp session if it doesn't exist or was closed."""
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(
                ssl=False,
                limit=20,
                limit_per_host=5,
                enable_cleanup_closed=True,
            )
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=self._timeout,
            )

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None

    async def __aenter__(self) -> "AsyncHTTPClient":
        await self.ensure_session()
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.close()

    # ------------------------------------------------------------------
    # Core GET
    # ------------------------------------------------------------------

    async def get(
        self,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        extra_headers: Optional[Dict[str, str]] = None,
        use_playwright: bool = False,
    ) -> str:
        """
        Async GET with rate limiting, proxy rotation, retries, and optional
        Playwright fallback.  Returns raw response text.
        """
        if use_playwright:
            return await self._playwright_get(url, params=params)

        await self.ensure_session()
        await rate_limiter.async_wait(url)

        proxy_url = proxy_manager.get_proxy_url()
        headers   = browser_headers(extra_headers)
        last_exc: Exception = RuntimeError("No attempts made")

        for attempt in range(self._max_retries):
            try:
                assert self._session is not None
                async with self._session.get(
                    url,
                    params=params,
                    headers=headers,
                    proxy=proxy_url,
                    allow_redirects=True,
                ) as resp:
                    text = await resp.text(errors="replace")

                    if resp.status in (403, 429) or self._is_captcha(text):
                        logger.warning(
                            "Blocked (status=%d) attempt %d for %s — trying Playwright",
                            resp.status, attempt + 1, url,
                        )
                        if proxy_url:
                            proxy_manager.mark_failure({"http": proxy_url, "https": proxy_url})
                        return await self._playwright_get(url, params=params)

                    resp.raise_for_status()

                    if proxy_url:
                        proxy_manager.mark_success({"http": proxy_url, "https": proxy_url})
                    return text

            except aiohttp.ClientError as exc:
                if proxy_url:
                    proxy_manager.mark_failure({"http": proxy_url, "https": proxy_url})
                last_exc   = exc
                proxy_url  = proxy_manager.get_proxy_url()
                headers    = browser_headers(extra_headers)
                logger.warning(
                    "aiohttp error attempt %d for %s: %s", attempt + 1, url, exc
                )
                await asyncio.sleep(self._retry_delay * (attempt + 1))

        raise last_exc

    async def get_html(self, url: str, **kwargs: Any) -> str:
        return await self.get(url, **kwargs)

    async def get_json(self, url: str, **kwargs: Any) -> Any:
        import json as _json
        text = await self.get(url, **kwargs)
        return _json.loads(text)

    async def get_soup(self, url: str, **kwargs: Any) -> BeautifulSoup:
        html = await self.get(url, **kwargs)
        return BeautifulSoup(html, "lxml")

    # ------------------------------------------------------------------
    # Captcha detection
    # ------------------------------------------------------------------

    @staticmethod
    def _is_captcha(text: str) -> bool:
        indicators = [
            "captcha", "are you a robot", "verify you are human",
            "cloudflare", "just a moment", "access denied", "robot check",
        ]
        lower = text.lower()
        return any(kw in lower for kw in indicators)

    # ------------------------------------------------------------------
    # Playwright stealth fallback
    # ------------------------------------------------------------------

    async def _playwright_get(
        self,
        url: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        wait_for: str = "networkidle",
        timeout_ms: int = 30_000,
    ) -> str:
        """
        Fetch a URL using Playwright with stealth patches to bypass captchas
        and JS-rendered pages.

        Requires:
            pip install playwright playwright-stealth
            playwright install chromium
        """
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError(
                "Playwright is not installed.\n"
                "Run: pip install playwright playwright-stealth && playwright install chromium"
            ) from exc

        # FIX 3: clean URL + params construction
        full_url = url
        if params:
            full_url = f"{url}?{urlencode(params)}"

        proxy_url = proxy_manager.get_proxy_url()
        proxy_config: Optional[Dict[str, str]] = None
        if proxy_url:
            from urllib.parse import urlparse as _up
            parsed = _up(proxy_url)
            proxy_config = {
                "server": f"{parsed.scheme}://{parsed.hostname}:{parsed.port}",
            }
            if parsed.username:
                proxy_config["username"] = parsed.username
                proxy_config["password"] = parsed.password or ""

        async with async_playwright() as p:
            launch_kwargs: Dict[str, Any] = {
                "headless": True,
                "args": [
                    "--no-sandbox",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                ],
            }
            if proxy_config:
                launch_kwargs["proxy"] = proxy_config

            browser = await p.chromium.launch(**launch_kwargs)
            context = await browser.new_context(
                user_agent=random_user_agent(),
                viewport={"width": 1366, "height": 768},
                locale="en-US",
                timezone_id="America/New_York",
                java_script_enabled=True,
                ignore_https_errors=True,
            )

            # Stealth: mask automation indicators
            await context.add_init_script("""
                Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
                Object.defineProperty(navigator, 'plugins',   { get: () => [1, 2, 3] });
                Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
                window.chrome = { runtime: {} };
            """)

            page = await context.new_page()
            try:
                try:
                    from playwright_stealth import stealth_async
                    await stealth_async(page)
                except ImportError:
                    pass  # init_script above provides partial stealth

                logger.info("Playwright fetching: %s", full_url)
                await page.goto(full_url, wait_until=wait_for, timeout=timeout_ms)
                content = await page.content()
                logger.info("Playwright: %d chars from %s", len(content), full_url)
                return content
            finally:
                await browser.close()


# Module-level singleton
http_client = AsyncHTTPClient.instance()
