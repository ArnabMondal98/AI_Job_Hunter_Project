"""
Startup Job Boards Scraper — async rewrite.

Crawls startup ATS platforms: Lever, Greenhouse, Ashby.
All requests run concurrently via aiohttp with proxy rotation and rate limiting.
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


class StartupBoardsInput(BaseModel):
    job_title: str = Field(..., description="Job title keyword to search for")
    location: str = Field(default="", description="Location filter (empty = all locations)")
    max_results: int = Field(default=30, description="Max total jobs to return across all platforms")
    platforms: List[str] = Field(
        default=["lever", "greenhouse", "ashby"],
        description="Platforms to scrape: lever, greenhouse, ashby"
    )


class StartupJobBoardsScraper(BaseTool):
    """
    Async scraper for Lever, Greenhouse, and Ashby ATS platforms.
    All company pages fetched concurrently with rate limiting.
    """

    name: str = "startup_job_boards_scraper"
    description: str = (
        "Scrapes startup job listings from ATS platforms: Lever (jobs.lever.co), "
        "Greenhouse (boards.greenhouse.io), and Ashby (jobs.ashbyhq.com). "
        "Uses concurrent async requests for speed. "
        "Great for finding startup opportunities before they hit traditional boards."
    )
    args_schema: Type[BaseModel] = StartupBoardsInput

    _lever_companies: List[str] = [
        "stripe", "airbnb", "lyft", "postman", "figma", "notion", "airtable",
        "scale-ai", "brex", "rippling", "lattice", "carta", "segment", "amplitude",
        "retool", "linear", "loom", "deel", "mercury", "ramp",
    ]
    _greenhouse_companies: List[str] = [
        "databricks", "snowflake", "confluent", "dbt-labs", "fivetran",
        "hightouch", "census", "stitch", "atlan", "castor", "monte-carlo",
        "anomalo", "soda-data", "re-data", "lightdash", "cube", "preset",
        "metaplane", "acceldata",
    ]
    _ashby_companies: List[str] = [
        "linear", "vercel", "raycast", "arc", "zed", "tinybird",
        "turso", "neon", "supabase", "planetscale", "xata", "hasura",
    ]

    def _run(
        self,
        job_title: str,
        location: str = "",
        max_results: int = 30,
        platforms: Optional[List[str]] = None,
    ) -> str:
        if platforms is None:
            platforms = ["lever", "greenhouse", "ashby"]
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import nest_asyncio
                nest_asyncio.apply()
            return loop.run_until_complete(
                self._async_run(job_title, location, max_results, platforms)
            )
        except RuntimeError:
            return asyncio.run(
                self._async_run(job_title, location, max_results, platforms)
            )

    async def _async_run(
        self,
        job_title: str,
        location: str,
        max_results: int,
        platforms: List[str],
    ) -> str:
        try:
            per_platform = max(10, max_results // max(1, len(platforms)))
            all_jobs: List[Dict[str, Any]] = []

            async with AsyncHTTPClient() as client:
                tasks = []
                if "lever" in platforms:
                    tasks.append(self._scrape_lever(client, job_title, location, per_platform))
                if "greenhouse" in platforms:
                    tasks.append(self._scrape_greenhouse(client, job_title, location, per_platform))
                if "ashby" in platforms:
                    tasks.append(self._scrape_ashby(client, job_title, location, per_platform))

                results = await asyncio.gather(*tasks, return_exceptions=True)

            for result in results:
                if isinstance(result, list):
                    all_jobs.extend(result)
                elif isinstance(result, Exception):
                    logger.warning("Platform scrape exception: %s", result)

            # Keyword filter
            keyword = job_title.lower()
            filtered = [
                j for j in all_jobs
                if keyword in j.get("title", "").lower()
                or any(keyword in s.lower() for s in j.get("skills", []))
            ] or all_jobs

            filtered = filtered[:max_results]

            return json.dumps(
                {
                    "success": True,
                    "source": "Startup ATS Boards",
                    "platforms_scraped": platforms,
                    "total_found": len(filtered),
                    "jobs": filtered,
                    "scraped_at": datetime.now().isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            )

        except Exception as e:
            logger.error("StartupJobBoardsScraper fatal error: %s", e)
            return json.dumps(
                {"success": False, "error": str(e), "source": "Startup ATS", "jobs": []}
            )

    # ------------------------------------------------------------------
    # Lever (concurrent per company)
    # ------------------------------------------------------------------

    async def _scrape_lever(
        self, client: AsyncHTTPClient, job_title: str, location: str, max_results: int
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        sem = asyncio.Semaphore(5)

        async def fetch_company(company: str) -> List[Dict[str, Any]]:
            async with sem:
                try:
                    url = f"https://api.lever.co/v0/postings/{company}?mode=json"
                    data = await client.get_json(url)
                    jobs = []
                    for posting in (data if isinstance(data, list) else []):
                        cats = posting.get("categories", {})
                        job_location = cats.get("location", location or "Remote")
                        team = cats.get("team", "")
                        commitment = cats.get("commitment", "")
                        created = posting.get("createdAt", 0)
                        posted_date = (
                            datetime.fromtimestamp(created / 1000).strftime("%Y-%m-%d")
                            if created
                            else ""
                        )
                        jobs.append({
                            "title": posting.get("text", ""),
                            "company": company.replace("-", " ").title(),
                            "location": job_location,
                            "salary": "",
                            "description": posting.get("descriptionPlain", "")[:300],
                            "url": posting.get("hostedUrl", f"https://jobs.lever.co/{company}/{posting.get('id','')}"),
                            "source": "Lever",
                            "skills": [team] if team else [],
                            "posting_date": posted_date,
                            "remote_option": "Remote" if "remote" in job_location.lower() else commitment,
                            "visa_sponsorship": "Unknown",
                        })
                    return jobs
                except Exception as e:
                    logger.debug("Lever %s failed: %s", company, e)
                    return []

        tasks = [fetch_company(c) for c in self._lever_companies[:15]]
        company_results = await asyncio.gather(*tasks, return_exceptions=True)
        for r in company_results:
            if isinstance(r, list):
                results.extend(r)
        logger.info("Lever: found %d jobs", len(results))
        return results

    # ------------------------------------------------------------------
    # Greenhouse (concurrent per company)
    # ------------------------------------------------------------------

    async def _scrape_greenhouse(
        self, client: AsyncHTTPClient, job_title: str, location: str, max_results: int
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        sem = asyncio.Semaphore(5)

        async def fetch_company(company: str) -> List[Dict[str, Any]]:
            async with sem:
                try:
                    url = f"https://boards-api.greenhouse.io/v1/boards/{company}/jobs"
                    data = await client.get_json(url)
                    jobs = []
                    for posting in data.get("jobs", []):
                        offices = posting.get("offices", [])
                        job_location = offices[0].get("name", location or "Remote") if offices else (location or "Remote")
                        departments = posting.get("departments", [])
                        dept = departments[0].get("name", "") if departments else ""
                        title = posting.get("title", "")
                        jobs.append({
                            "title": title,
                            "company": company.replace("-", " ").title(),
                            "location": job_location,
                            "salary": "",
                            "description": f"{title} role at {company.title()} — {dept}",
                            "url": posting.get("absolute_url", ""),
                            "source": "Greenhouse",
                            "skills": [dept] if dept else [],
                            "posting_date": posting.get("updated_at", "")[:10],
                            "remote_option": "Remote" if "remote" in job_location.lower() else "",
                            "visa_sponsorship": "Unknown",
                        })
                    return jobs
                except Exception as e:
                    logger.debug("Greenhouse %s failed: %s", company, e)
                    return []

        tasks = [fetch_company(c) for c in self._greenhouse_companies[:15]]
        company_results = await asyncio.gather(*tasks, return_exceptions=True)
        for r in company_results:
            if isinstance(r, list):
                results.extend(r)
        logger.info("Greenhouse: found %d jobs", len(results))
        return results

    # ------------------------------------------------------------------
    # Ashby (concurrent per company)
    # ------------------------------------------------------------------

    async def _scrape_ashby(
        self, client: AsyncHTTPClient, job_title: str, location: str, max_results: int
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        sem = asyncio.Semaphore(3)

        async def fetch_company(company: str) -> List[Dict[str, Any]]:
            async with sem:
                try:
                    url = f"https://jobs.ashbyhq.com/{company}"
                    html = await client.get(url)
                    soup = BeautifulSoup(html, "lxml")
                    jobs = []
                    for script in soup.find_all("script", type="application/json"):
                        try:
                            data = json.loads(script.string or "{}")
                            postings = (
                                data.get("jobPostings", [])
                                or data.get("jobs", [])
                                or []
                            )
                            for posting in postings:
                                title = posting.get("title", "")
                                if not title:
                                    continue
                                job_location = posting.get("locationName", location or "Remote")
                                jobs.append({
                                    "title": title,
                                    "company": company.replace("-", " ").title(),
                                    "location": job_location,
                                    "salary": "",
                                    "description": posting.get("descriptionHtml", f"{title} at {company}")[:300],
                                    "url": f"https://jobs.ashbyhq.com/{company}/{posting.get('id','')}",
                                    "source": "Ashby",
                                    "skills": [],
                                    "posting_date": posting.get("publishedDate", "")[:10],
                                    "remote_option": "Remote" if "remote" in job_location.lower() else "",
                                    "visa_sponsorship": "Unknown",
                                })
                        except Exception:
                            continue
                    return jobs
                except Exception as e:
                    logger.debug("Ashby %s failed: %s", company, e)
                    return []

        tasks = [fetch_company(c) for c in self._ashby_companies[:10]]
        company_results = await asyncio.gather(*tasks, return_exceptions=True)
        for r in company_results:
            if isinstance(r, list):
                results.extend(r)
        logger.info("Ashby: found %d jobs", len(results))
        return results
