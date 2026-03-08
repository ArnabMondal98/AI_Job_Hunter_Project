"""
Wellfound (formerly AngelList Talent) Scraper — async rewrite.
Uses Playwright stealth by default (JS-rendered site).
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Dict, List, Optional, Type

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from crewai.tools import BaseTool

from .async_http_client import AsyncHTTPClient

logger = logging.getLogger(__name__)


class WellfoundScraperInput(BaseModel):
    job_title: str = Field(..., description="Job title or role keyword to search")
    location: str = Field(default="Remote", description="Location filter (Remote, US, India, etc.)")
    max_results: int = Field(default=20, description="Maximum number of jobs to return")


class WellfoundScraper(BaseTool):
    """Async Wellfound scraper — uses Playwright stealth for JS-rendered pages."""

    name: str = "wellfound_jobs_scraper"
    description: str = (
        "Scrapes startup job listings from Wellfound (formerly AngelList Talent). "
        "Great for finding remote-friendly startup roles with equity. "
        "Returns job title, company, location, salary, equity, and URL."
    )
    args_schema: Type[BaseModel] = WellfoundScraperInput

    _BASE_URL: str = "https://wellfound.com/jobs"

    def _run(
        self,
        job_title: str,
        location: str = "Remote",
        max_results: int = 20,
    ) -> str:
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import nest_asyncio
                nest_asyncio.apply()
            return loop.run_until_complete(
                self._async_run(job_title, location, max_results)
            )
        except RuntimeError:
            return asyncio.run(self._async_run(job_title, location, max_results))

    async def _async_run(self, job_title: str, location: str, max_results: int) -> str:
        try:
            role_slug = job_title.lower().replace(" ", "-")
            loc_slug = location.lower().replace(" ", "-")

            urls_to_try = [
                f"{self._BASE_URL}?role={role_slug}&location={loc_slug}",
                f"{self._BASE_URL}?q={job_title}&location={location}",
                self._BASE_URL,
            ]

            html = ""
            async with AsyncHTTPClient() as client:
                for url in urls_to_try:
                    try:
                        # Wellfound is heavily JS-rendered — use Playwright
                        html = await client.get(url, use_playwright=True)
                        if html and len(html) > 2000:
                            break
                    except Exception as e:
                        logger.warning("Wellfound attempt failed for %s: %s", url, e)
                        # Fallback to regular aiohttp
                        try:
                            html = await client.get(url, use_playwright=False)
                            if html and len(html) > 2000:
                                break
                        except Exception:
                            continue

            if not html:
                return json.dumps({
                    "success": False,
                    "error": "Could not reach Wellfound",
                    "source": "Wellfound",
                    "jobs": [],
                })

            soup = BeautifulSoup(html, "lxml")
            jobs = self._extract_from_next_data(soup, job_title, location)
            if not jobs:
                jobs = self._extract_from_html(soup, job_title, location)

            all_jobs = jobs[:max_results]

            return json.dumps(
                {
                    "success": True,
                    "source": "Wellfound",
                    "total_found": len(all_jobs),
                    "jobs": all_jobs,
                    "scraped_at": datetime.now().isoformat(),
                    "note": "Wellfound uses dynamic rendering; sign-in may be required for full data.",
                },
                ensure_ascii=False,
                indent=2,
            )

        except Exception as e:
            logger.error("WellfoundScraper fatal error: %s", e)
            return json.dumps(
                {"success": False, "error": str(e), "source": "Wellfound", "jobs": []}
            )

    def _extract_from_next_data(
        self, soup: BeautifulSoup, job_title: str, location: str
    ) -> List[Dict[str, Any]]:
        script = soup.find("script", id="__NEXT_DATA__")
        if not script:
            return []
        try:
            data = json.loads(script.string)
            jobs_raw = (
                data.get("props", {}).get("pageProps", {}).get("jobs", [])
                or data.get("props", {}).get("pageProps", {}).get("jobListings", [])
            )
            results = []
            for job in jobs_raw:
                results.append({
                    "title": job.get("title", job.get("role", "")),
                    "company": job.get("startup", {}).get("name", job.get("company", "")),
                    "location": job.get("locationNames", [location])[0]
                    if job.get("locationNames")
                    else location,
                    "salary": f"{job.get('currency','')}{job.get('minSalary','')}-{job.get('maxSalary','')}".strip("-"),
                    "description": job.get("description", ""),
                    "url": f"https://wellfound.com/jobs/{job.get('id', '')}",
                    "source": "Wellfound",
                    "skills": job.get("skills", []),
                    "posting_date": job.get("createdAt", ""),
                    "remote_option": "Remote" if job.get("remote") else "On-site",
                    "visa_sponsorship": "Yes" if job.get("visaSponsorship") else "Unknown",
                })
            return results
        except Exception as e:
            logger.debug("Next.js data extraction failed: %s", e)
            return []

    def _extract_from_html(
        self, soup: BeautifulSoup, job_title: str, location: str
    ) -> List[Dict[str, Any]]:
        results = []
        cards = soup.find_all("div", attrs={"data-test": "JobListingCard"})
        if not cards:
            cards = soup.find_all(
                "div",
                class_=lambda c: c and "job" in c.lower() and "card" in c.lower(),
            )
        for card in cards:
            try:
                title_el = card.find(["h2", "h3", "a"])
                title = title_el.get_text(strip=True) if title_el else job_title
                company_el = card.find(
                    "span", class_=lambda c: c and "company" in str(c).lower()
                )
                company = company_el.get_text(strip=True) if company_el else ""
                link_el = card.find("a", href=True)
                href = link_el["href"] if link_el else ""
                url = f"https://wellfound.com{href}" if href.startswith("/") else href
                results.append({
                    "title": title,
                    "company": company,
                    "location": location,
                    "salary": "",
                    "description": "",
                    "url": url,
                    "source": "Wellfound",
                    "skills": [],
                    "posting_date": "",
                    "remote_option": "Remote" if "remote" in location.lower() else "",
                    "visa_sponsorship": "Unknown",
                })
            except Exception:
                continue
        return results
