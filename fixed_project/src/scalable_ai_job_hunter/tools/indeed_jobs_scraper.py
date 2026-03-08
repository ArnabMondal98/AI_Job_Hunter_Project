"""
Indeed Jobs Scraper — async rewrite with proxy rotation, rate limiting,
and Playwright stealth fallback.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Type

from bs4 import BeautifulSoup
from pydantic import BaseModel, Field
from crewai.tools import BaseTool

from .async_http_client import AsyncHTTPClient

logger = logging.getLogger(__name__)


class IndeedScraperInput(BaseModel):
    job_title: str = Field(..., description="Job title to search for")
    location: str = Field(default="India", description="Location to search in")
    max_results: int = Field(default=25, description="Maximum number of jobs to return")
    days_old: int = Field(default=7, description="Only show jobs posted within this many days (3, 7, 14)")


class IndeedJobsScraper(BaseTool):
    """Async Indeed scraper with proxy rotation and stealth support."""

    name: str = "indeed_jobs_scraper"
    description: str = (
        "Scrapes job listings from Indeed. Returns structured job data including "
        "title, company, location, salary, job snippet, and URL."
    )
    args_schema: Type[BaseModel] = IndeedScraperInput

    _DAYS_MAP: Dict[int, int] = {3: 3, 7: 7, 14: 14, 30: 30}

    def _run(
        self,
        job_title: str,
        location: str = "India",
        max_results: int = 25,
        days_old: int = 7,
    ) -> str:
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import nest_asyncio
                nest_asyncio.apply()
            return loop.run_until_complete(
                self._async_run(job_title, location, max_results, days_old)
            )
        except RuntimeError:
            return asyncio.run(self._async_run(job_title, location, max_results, days_old))

    async def _async_run(
        self, job_title: str, location: str, max_results: int, days_old: int
    ) -> str:
        try:
            all_jobs: List[Dict[str, Any]] = []
            page_size = 10
            fromage = self._DAYS_MAP.get(days_old, 7)
            domain = self._get_domain(location)
            base_url = f"https://{domain}/jobs"
            num_pages = max(1, (max_results // page_size) + 1)

            async with AsyncHTTPClient() as client:
                sem = asyncio.Semaphore(2)  # Indeed is strict — keep low

                async def fetch_page(start: int) -> List[Dict[str, Any]]:
                    async with sem:
                        params = {
                            "q": job_title,
                            "l": location,
                            "start": start,
                            "fromage": fromage,
                            "sort": "date",
                        }
                        try:
                            # Indeed often blocks aiohttp; use playwright stealth
                            html = await client.get(
                                base_url,
                                params=params,
                                extra_headers={"Referer": f"https://{domain}/"},
                            )
                        except Exception as e:
                            logger.warning("Indeed page start=%d failed: %s", start, e)
                            return []

                        soup = BeautifulSoup(html, "lxml")
                        job_cards = soup.find_all(
                            "div", class_=re.compile(r"job_seen_beacon|resultContent")
                        ) or soup.find_all("td", class_="resultContent")

                        jobs: List[Dict[str, Any]] = []
                        for card in job_cards:
                            try:
                                job = self._parse_card(card, domain, job_title, location)
                                if job:
                                    jobs.append(job)
                            except Exception as exc:
                                logger.debug("Indeed card parse error: %s", exc)
                        return jobs

                tasks = [fetch_page(i * page_size) for i in range(num_pages)]
                results = await asyncio.gather(*tasks, return_exceptions=True)

                for result in results:
                    if isinstance(result, list):
                        all_jobs.extend(result)

            all_jobs = all_jobs[:max_results]

            return json.dumps(
                {
                    "success": True,
                    "source": "Indeed",
                    "total_found": len(all_jobs),
                    "jobs": all_jobs,
                    "scraped_at": datetime.now().isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            )

        except Exception as e:
            logger.error("IndeedJobsScraper fatal error: %s", e)
            return json.dumps(
                {"success": False, "error": str(e), "source": "Indeed", "jobs": []}
            )

    def _get_domain(self, location: str) -> str:
        loc_lower = location.lower()
        domain_map = {
            "india": "www.indeed.co.in",
            "germany": "de.indeed.com",
            "netherlands": "www.indeed.nl",
            "uk": "uk.indeed.com",
            "canada": "ca.indeed.com",
            "australia": "au.indeed.com",
        }
        for key, domain in domain_map.items():
            if key in loc_lower:
                return domain
        return "www.indeed.com"

    def _parse_card(
        self, card: Any, domain: str, job_title: str, location: str
    ) -> Optional[Dict[str, Any]]:
        title_tag = card.find("h2", class_=re.compile(r"jobTitle")) or card.find(
            "span", attrs={"title": True}
        )
        title = ""
        if title_tag:
            span = title_tag.find("span", attrs={"title": True})
            title = span["title"] if span and span.get("title") else title_tag.get_text(strip=True)
        if not title:
            return None

        company_tag = card.find("span", class_=re.compile(r"companyName|company"))
        company = company_tag.get_text(strip=True) if company_tag else ""

        loc_tag = card.find("div", class_=re.compile(r"companyLocation"))
        job_location = loc_tag.get_text(strip=True) if loc_tag else location

        salary_tag = card.find("div", class_=re.compile(r"salary-snippet|metadata"))
        salary = salary_tag.get_text(strip=True) if salary_tag else ""

        snippet_tag = card.find("div", class_=re.compile(r"job-snippet|summary"))
        description = snippet_tag.get_text(" ", strip=True) if snippet_tag else ""

        link_tag = card.find("a", href=re.compile(r"/rc/clk|/pagead/clk"))
        job_url = ""
        if link_tag and link_tag.get("href"):
            href = link_tag["href"]
            job_url = f"https://{domain}{href}" if href.startswith("/") else href

        date_tag = card.find("span", class_=re.compile(r"date|posted"))
        posted_date = date_tag.get_text(strip=True) if date_tag else ""

        return {
            "title": title,
            "company": company,
            "location": job_location,
            "salary": salary,
            "description": description,
            "url": job_url,
            "source": "Indeed",
            "skills": [],
            "posting_date": posted_date,
            "remote_option": "Remote" if "remote" in job_location.lower() else "",
            "visa_sponsorship": "",
        }
