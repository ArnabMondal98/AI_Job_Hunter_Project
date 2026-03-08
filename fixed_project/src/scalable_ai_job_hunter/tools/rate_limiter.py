"""
rate_limiter.py — Token-bucket rate limiter for HTTP requests.

Features:
  - Per-domain rate limiting (configurable per site)
  - Async-compatible (works with asyncio.sleep)
  - Thread-safe for sync code
  - Jitter to avoid thundering herd
  - Global fallback limit
"""
from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Dict, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Token bucket
# ---------------------------------------------------------------------------

@dataclass
class TokenBucket:
    """
    Classic token-bucket rate limiter.

    rate        tokens added per second
    capacity    max tokens in bucket
    """
    rate: float          # tokens/sec
    capacity: float      # max tokens
    _tokens: float = field(init=False)
    _last_refill: float = field(init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def __post_init__(self) -> None:
        self._tokens = self.capacity
        self._last_refill = time.monotonic()

    def _refill(self) -> None:
        now = time.monotonic()
        elapsed = now - self._last_refill
        self._tokens = min(self.capacity, self._tokens + elapsed * self.rate)
        self._last_refill = now

    def consume(self, tokens: float = 1.0) -> float:
        """
        Consume `tokens` from the bucket.
        Returns the wait time in seconds before the request is allowed.
        Returns 0.0 if tokens are immediately available.
        """
        with self._lock:
            self._refill()
            if self._tokens >= tokens:
                self._tokens -= tokens
                return 0.0
            # How long until we have enough tokens?
            wait = (tokens - self._tokens) / self.rate
            return wait

    def wait_and_consume(self, tokens: float = 1.0, jitter: float = 0.2) -> None:
        """Blocking wait until a token is available, then consume it."""
        wait = self.consume(tokens)
        if wait > 0:
            sleep_time = wait + random.uniform(0, jitter)
            logger.debug("Rate limiter sleeping %.2fs", sleep_time)
            time.sleep(sleep_time)

    async def async_wait_and_consume(self, tokens: float = 1.0, jitter: float = 0.2) -> None:
        """Async wait until a token is available, then consume it."""
        wait = self.consume(tokens)
        if wait > 0:
            sleep_time = wait + random.uniform(0, jitter)
            logger.debug("Async rate limiter sleeping %.2fs", sleep_time)
            await asyncio.sleep(sleep_time)


# ---------------------------------------------------------------------------
# Multi-domain rate limiter
# ---------------------------------------------------------------------------

# Default per-domain limits (requests per second)
_DOMAIN_LIMITS: Dict[str, float] = {
    "linkedin.com":   0.5,   # 1 req per 2s
    "indeed.com":     0.4,   # 1 req per 2.5s
    "indeed.co.in":   0.4,
    "naukri.com":     0.6,   # 1 req per ~1.7s
    "wellfound.com":  0.4,
    "lever.co":       1.0,   # 1 req/s (public API)
    "greenhouse.io":  1.0,
    "ashbyhq.com":    1.0,
    "google.com":     0.3,   # 1 req per ~3.3s
    "_default":       0.5,   # fallback for unknown domains
}

# Burst capacity multiplier (how many tokens the bucket can hold)
_BURST_MULTIPLIER = 3


class RateLimiter:
    """
    Global rate limiter singleton. Keyed by domain name.
    Thread-safe and async-compatible.
    """

    _instance: Optional["RateLimiter"] = None

    def __new__(cls) -> "RateLimiter":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._buckets: Dict[str, TokenBucket] = {}
            cls._instance._lock = threading.Lock()
        return cls._instance

    def _get_bucket(self, domain: str) -> TokenBucket:
        with self._lock:
            if domain not in self._buckets:
                # Look up rate for this domain (or suffix match)
                rate = _DOMAIN_LIMITS.get("_default", 0.5)
                for key, r in _DOMAIN_LIMITS.items():
                    if key != "_default" and (domain.endswith(key) or key in domain):
                        rate = r
                        break
                self._buckets[domain] = TokenBucket(
                    rate=rate,
                    capacity=rate * _BURST_MULTIPLIER,
                )
                logger.debug("Created rate bucket for %s: %.2f req/s", domain, rate)
            return self._buckets[domain]

    @staticmethod
    def _extract_domain(url: str) -> str:
        try:
            from urllib.parse import urlparse
            parsed = urlparse(url)
            return parsed.netloc.lower().lstrip("www.")
        except Exception:
            return "_default"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def wait(self, url: str, jitter: float = 0.3) -> None:
        """Synchronously wait for rate limit before making a request to `url`."""
        domain = self._extract_domain(url)
        bucket = self._get_bucket(domain)
        bucket.wait_and_consume(jitter=jitter)

    async def async_wait(self, url: str, jitter: float = 0.3) -> None:
        """Asynchronously wait for rate limit before making a request to `url`."""
        domain = self._extract_domain(url)
        bucket = self._get_bucket(domain)
        await bucket.async_wait_and_consume(jitter=jitter)

    def set_domain_rate(self, domain: str, rate: float) -> None:
        """Override the rate for a specific domain (tokens per second)."""
        with self._lock:
            self._buckets[domain] = TokenBucket(
                rate=rate,
                capacity=rate * _BURST_MULTIPLIER,
            )
            logger.info("Rate for %s set to %.2f req/s", domain, rate)

    def status(self) -> Dict[str, float]:
        """Return current token counts for all active buckets."""
        with self._lock:
            return {
                domain: round(bucket._tokens, 2)
                for domain, bucket in self._buckets.items()
            }


# Module-level singleton
rate_limiter = RateLimiter()
