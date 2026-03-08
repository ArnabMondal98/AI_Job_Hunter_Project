"""
proxy_manager.py — Rotating proxy pool for all HTTP requests.

FIXES APPLIED
=============
1. asyncio.get_event_loop().is_running() in __init__ removed — calling
   asyncio.get_event_loop() outside an async context emits a
   DeprecationWarning in Python 3.10 and raises RuntimeError in 3.12+.
   The lock was only used in one place and was never awaited, so it is
   replaced with a plain threading.Lock for all sync paths.
2. All asyncio usage removed from __init__ and __new__ — proxy_manager is
   a pure sync/thread-safe singleton; async callers just call get_proxy_url()
   and use the result in their own async code.

Supports
--------
- Environment-variable-configured proxy pools (Bright Data, Oxylabs, etc.)
- Automatic proxy health-checking and rotation with scored selection
- Per-proxy ban / recovery logic

Environment Variables
---------------------
USE_PROXIES         true/false — disable entirely (default true)
PROXY_LIST          comma-separated full proxy URLs
                    e.g. http://user:pass@host:port,http://…
PROXY_USERNAME      shared username (used with PROXY_HOST_LIST)
PROXY_PASSWORD      shared password
PROXY_HOST_LIST     comma-separated host:port pairs
"""
from __future__ import annotations

import logging
import os
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import requests

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass
class Proxy:
    url: str
    failures: int = 0
    successes: int = 0
    last_used: float = 0.0
    banned_until: float = 0.0   # epoch; 0 means not banned

    @property
    def is_available(self) -> bool:
        return time.time() >= self.banned_until

    @property
    def score(self) -> float:
        total = self.failures + self.successes
        if total == 0:
            return 1.0
        return self.successes / total - (self.failures * 0.3)

    def mark_failure(self, ban_seconds: int = 300) -> None:
        self.failures += 1
        if self.failures >= 3:
            self.banned_until = time.time() + ban_seconds
            logger.warning(
                "Proxy %s banned for %ds after %d failures",
                self.url, ban_seconds, self.failures,
            )

    def mark_success(self) -> None:
        self.successes += 1
        self.failures = max(0, self.failures - 1)


# ---------------------------------------------------------------------------
# Proxy Manager singleton
# ---------------------------------------------------------------------------

class ProxyManager:
    """Thread-safe rotating proxy pool singleton."""

    _instance: Optional["ProxyManager"] = None

    def __new__(cls) -> "ProxyManager":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self) -> None:
        if self._initialized:   # type: ignore[has-type]
            return
        self._initialized = True
        self._proxies: List[Proxy] = []
        # FIX 1: plain threading.Lock only — no asyncio objects in __init__
        self._lock = threading.Lock()
        self._enabled = os.getenv("USE_PROXIES", "true").lower() != "false"
        self._load_proxies()

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def _load_proxies(self) -> None:
        proxy_urls: List[str] = []

        raw_list = os.getenv("PROXY_LIST", "")
        if raw_list:
            proxy_urls.extend(p.strip() for p in raw_list.split(",") if p.strip())

        host_list  = os.getenv("PROXY_HOST_LIST", "")
        username   = os.getenv("PROXY_USERNAME", "")
        password   = os.getenv("PROXY_PASSWORD", "")
        if host_list:
            for host in host_list.split(","):
                host = host.strip()
                if not host:
                    continue
                if username and password:
                    proxy_urls.append(f"http://{username}:{password}@{host}")
                else:
                    proxy_urls.append(f"http://{host}")

        seen: set = set()
        for url in proxy_urls:
            if url not in seen:
                seen.add(url)
                self._proxies.append(Proxy(url=url))

        if self._proxies:
            logger.info("ProxyManager: loaded %d proxies", len(self._proxies))
        else:
            logger.info("ProxyManager: no proxies configured — direct connections will be used")

    def reload(self) -> None:
        """Hot-reload proxy list from environment variables."""
        with self._lock:
            self._proxies.clear()
            self._load_proxies()

    # ------------------------------------------------------------------
    # Selection
    # ------------------------------------------------------------------

    def get_proxy(self) -> Optional[Dict[str, str]]:
        """Return a proxy dict for requests/aiohttp, or None for direct connections."""
        if not self._enabled or not self._proxies:
            return None

        with self._lock:
            available = [p for p in self._proxies if p.is_available]

        if not available:
            logger.warning("All proxies banned — using direct connection")
            return None

        # Weighted random selection (higher score = preferred)
        total = sum(max(0.01, p.score) for p in available)
        rand = random.uniform(0, total)
        cumulative = 0.0
        chosen = available[0]
        for proxy in available:
            cumulative += max(0.01, proxy.score)
            if rand <= cumulative:
                chosen = proxy
                break

        chosen.last_used = time.time()
        return {"http": chosen.url, "https": chosen.url}

    def get_proxy_url(self) -> Optional[str]:
        """Return a single proxy URL string (for aiohttp connector)."""
        d = self.get_proxy()
        return d["http"] if d else None

    def mark_success(self, proxy_dict: Optional[Dict[str, str]]) -> None:
        if not proxy_dict:
            return
        url = proxy_dict.get("http") or proxy_dict.get("https")
        for p in self._proxies:
            if p.url == url:
                p.mark_success()
                break

    def mark_failure(
        self, proxy_dict: Optional[Dict[str, str]], ban_seconds: int = 300
    ) -> None:
        if not proxy_dict:
            return
        url = proxy_dict.get("http") or proxy_dict.get("https")
        for p in self._proxies:
            if p.url == url:
                p.mark_failure(ban_seconds)
                break

    # ------------------------------------------------------------------
    # requests convenience wrapper
    # ------------------------------------------------------------------

    def get(self, url: str, **kwargs: object) -> requests.Response:
        """
        Drop-in for requests.get() with automatic proxy rotation, retries,
        and failure tracking.
        """
        max_retries: int = int(kwargs.pop("max_retries", 3))  # type: ignore[arg-type]
        last_exc: Exception = RuntimeError("No attempts made")

        for attempt in range(max_retries):
            proxy = self.get_proxy()
            try:
                resp = requests.get(url, proxies=proxy, **kwargs)  # type: ignore[arg-type]
                resp.raise_for_status()
                self.mark_success(proxy)
                return resp
            except requests.HTTPError as exc:
                status = exc.response.status_code if exc.response is not None else 0
                ban = 600 if status in (429, 403) else 300
                self.mark_failure(proxy, ban)
                last_exc = exc
                logger.warning("HTTP %d on attempt %d for %s", status, attempt + 1, url)
            except requests.RequestException as exc:
                self.mark_failure(proxy)
                last_exc = exc
                logger.warning("Request error attempt %d for %s: %s", attempt + 1, url, exc)

            time.sleep(1.5 * (attempt + 1))

        raise last_exc

    # ------------------------------------------------------------------
    # Status
    # ------------------------------------------------------------------

    def status(self) -> Dict[str, object]:
        return {
            "enabled":   self._enabled,
            "total":     len(self._proxies),
            "available": sum(1 for p in self._proxies if p.is_available),
            "banned":    sum(1 for p in self._proxies if not p.is_available),
        }


# Module-level singleton — instantiated once at import time
proxy_manager = ProxyManager()
