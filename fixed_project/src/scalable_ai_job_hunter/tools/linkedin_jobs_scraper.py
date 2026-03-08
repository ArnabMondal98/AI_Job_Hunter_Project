"""
LinkedIn Jobs Scraper — async rewrite.

Uses aiohttp via AsyncHTTPClient with:
  - Proxy rotation
  - Rate limiting
  - Playwright stealth fallback
  - Concurrent page fetching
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
from .rate_limiter import rate_limiter

logger = logging.getLogger(__name__)


class LinkedInScraperInput(BaseModel):
    job_title: str = Field(..., description="Job title to search for, e.g. 'Data Analyst'")
    location: str = Field(default="India", description="Location filter, e.g. 'India', 'Germany', 'Remote'")
    max_results: int = Field(default=25, description="Max number of jobs to return (max 100)")
    remote_only: bool = Field(default=False, description="Filter for remote jobs only")


class LinkedInJobsScraper(BaseTool):
    """Async LinkedIn Jobs scraper with proxy rotation and stealth support."""

    name: str = "linkedin_jobs_scraper"
    description: str = (
        "Scrapes job listings from LinkedIn Jobs public search. "
        "Returns structured job data including title, company, location, description, "
        "salary (if available), and job URL. Supports location and remote filtering."
    )
    args_schema: Type[BaseModel] = LinkedInScraperInput

    _BASE_URL: str = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"

    def _run(
        self,
        job_title: str,
        location: str = "India",
        max_results: int = 25,
        remote_only: bool = False,
    ) -> str:
        """Sync entry point required by CrewAI — delegates to async implementation."""
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import nest_asyncio
                nest_asyncio.apply()
            return loop.run_until_complete(
                self._async_run(job_title, location, max_results, remote_only)
            )
        except RuntimeError:
            return asyncio.run(
                self._async_run(job_title, location, max_results, remote_only)
            )

    async def _async_run(
        self,
        job_title: str,
        location: str,
        max_results: int,
        remote_only: bool,
    ) -> str:
        try:
            all_jobs: List[Dict[str, Any]] = []
            page_size = 25
            max_pages = max(1, (max_results // page_size) + 1)

            async with AsyncHTTPClient() as client:
                sem = asyncio.Semaphore(3)

                async def fetch_page(start: int) -> List[Dict[str, Any]]:
                    async with sem:
                        params: Dict[str, Any] = {
                            "keywords": job_title,
                            "location": location,
                            "start": start,
                            "f_TPR": "r86400",
                        }
                        if remote_only:
                            params["f_WT"] = "2"

                        try:
                            html = await client.get(self._BASE_URL, params=params)
                        except Exception as e:
                            logger.warning("LinkedIn page start=%d failed: %s", start, e)
                            return []

                        soup = BeautifulSoup(html, "lxml")
                        jobs: List[Dict[str, Any]] = []
                        for card in soup.find_all("li"):
                            try:
                                job = self._parse_card(card, job_title, location)
                                if job:
                                    jobs.append(job)
                            except Exception as exc:
                                logger.debug("LinkedIn card parse error: %s", exc)
                        return jobs

                tasks = [fetch_page(page * page_size) for page in range(max_pages)]
                results = await asyncio.gather(*tasks, return_exceptions=True)

                for result in results:
                    if isinstance(result, list):
                        all_jobs.extend(result)
                    elif isinstance(result, Exception):
                        logger.warning("LinkedIn page exception: %s", result)

            all_jobs = all_jobs[:max_results]

            return json.dumps(
                {
                    "success": True,
                    "source": "LinkedIn",
                    "total_found": len(all_jobs),
                    "jobs": all_jobs,
                    "scraped_at": datetime.now().isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            )

        except Exception as e:
            logger.error("LinkedInJobsScraper fatal error: %s", e)
            return json.dumps(
                {"success": False, "error": str(e), "source": "LinkedIn", "jobs": []}
            )

    def _parse_card(self, card: Any, job_title: str, location: str) -> Optional[Dict[str, Any]]:
        title_tag = card.find("h3", class_="base-search-card__title")
        title = title_tag.get_text(strip=True) if title_tag else ""
        if not title:
            return None

        company_tag = card.find("h4", class_="base-search-card__subtitle")
        company = company_tag.get_text(strip=True) if company_tag else ""

        loc_tag = card.find("span", class_="job-search-card__location")
        job_location = loc_tag.get_text(strip=True) if loc_tag else location

        link_tag = card.find("a", class_="base-card__full-link")
        job_url = link_tag["href"].split("?")[0] if link_tag and link_tag.get("href") else ""

        date_tag = card.find("time")
        posted_date = date_tag.get("datetime", "") if date_tag else ""

        remote_tag = card.find("span", class_="job-search-card__benefits")
        remote_option = remote_tag.get_text(strip=True) if remote_tag else ""

        return {
            "title": title,
            "company": company,
            "location": job_location,
            "salary": "",
            "description": f"LinkedIn job posting for {title} at {company}",
            "url": job_url,
            "source": "LinkedIn",
            "skills": self._infer_skills(title),
            "posting_date": posted_date,
            "remote_option": remote_option,
            "visa_sponsorship": "",
        }

    def _infer_skills(self, title: str) -> List[str]:
        skill_map = {
            "data analyst": ["SQL", "Python", "Excel", "Power BI", "Tableau"],
            "business analyst": ["SQL", "Excel", "Requirements", "Stakeholder Management"],
            "power bi": ["Power BI", "DAX", "SQL", "Data Modeling"],
            "python": ["Python", "Pandas", "NumPy"],
            "machine learning": ["Python", "ML", "TensorFlow", "Scikit-learn"],
        }
        title_lower = title.lower()
        for key, skills in skill_map.items():
            if key in title_lower:
                return skills
        return []
