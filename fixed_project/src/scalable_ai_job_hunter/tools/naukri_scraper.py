"""
Naukri.com Scraper — async rewrite with proxy rotation and rate limiting.
India's largest job portal.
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


class NaukriScraperInput(BaseModel):
    job_title: str = Field(..., description="Job title to search on Naukri")
    location: str = Field(default="India", description="City or state in India, e.g. 'Bangalore', 'Mumbai'")
    experience_years: int = Field(default=4, description="Years of experience for filtering")
    max_results: int = Field(default=25, description="Maximum number of jobs to return")


class NaukriScraper(BaseTool):
    """Async Naukri.com scraper with proxy rotation and stealth support."""

    name: str = "naukri_jobs_scraper"
    description: str = (
        "Scrapes job listings from Naukri.com, India's largest job portal. "
        "Returns job title, company, location, experience required, salary, "
        "skills, and job URL. Ideal for Data Analyst roles in Indian market."
    )
    args_schema: Type[BaseModel] = NaukriScraperInput

    _BASE_URL: str = "https://www.naukri.com"
    _API_URL: str = "https://www.naukri.com/jobapi/v3/search"

    def _run(
        self,
        job_title: str,
        location: str = "India",
        experience_years: int = 4,
        max_results: int = 25,
    ) -> str:
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import nest_asyncio
                nest_asyncio.apply()
            return loop.run_until_complete(
                self._async_run(job_title, location, experience_years, max_results)
            )
        except RuntimeError:
            return asyncio.run(
                self._async_run(job_title, location, experience_years, max_results)
            )

    async def _async_run(
        self,
        job_title: str,
        location: str,
        experience_years: int,
        max_results: int,
    ) -> str:
        try:
            all_jobs: List[Dict[str, Any]] = []
            page_size = 20
            num_pages = max(1, (max_results // page_size) + 1)

            async with AsyncHTTPClient() as client:
                sem = asyncio.Semaphore(2)

                async def fetch_page(page: int) -> List[Dict[str, Any]]:
                    async with sem:
                        params = {
                            "noOfResults": page_size,
                            "urlType": "search_by_keyword",
                            "searchType": "adv",
                            "keyword": job_title,
                            "location": location if location.lower() != "india" else "",
                            "experience": experience_years,
                            "pageNo": page,
                            "sort": "1",
                            "seoKey": "jobs-in-india",
                            "src": "jobsearchDesk",
                        }
                        try:
                            data = await client.get_json(
                                self._API_URL,
                                params=params,
                                extra_headers={
                                    "Accept": "application/json",
                                    "appid": "109",
                                    "systemid": "Naukri",
                                    "Referer": "https://www.naukri.com/",
                                },
                            )
                            jobs_raw = data.get("jobDetails", [])
                            return [j for j in (self._parse_api_job(jr) for jr in jobs_raw) if j]
                        except json.JSONDecodeError:
                            # JSON failed — fall back to HTML
                            return await self._scrape_html_page(client, job_title, location, page)
                        except Exception as e:
                            logger.warning("Naukri API page %d failed: %s", page, e)
                            return await self._scrape_html_page(client, job_title, location, page)

                tasks = [fetch_page(p) for p in range(1, num_pages + 1)]
                results = await asyncio.gather(*tasks, return_exceptions=True)

                for result in results:
                    if isinstance(result, list):
                        all_jobs.extend(result)

            all_jobs = all_jobs[:max_results]

            return json.dumps(
                {
                    "success": True,
                    "source": "Naukri",
                    "total_found": len(all_jobs),
                    "jobs": all_jobs,
                    "scraped_at": datetime.now().isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            )

        except Exception as e:
            logger.error("NaukriScraper fatal error: %s", e)
            return json.dumps(
                {"success": False, "error": str(e), "source": "Naukri", "jobs": []}
            )

    async def _scrape_html_page(
        self, client: AsyncHTTPClient, job_title: str, location: str, page: int
    ) -> List[Dict[str, Any]]:
        results: List[Dict[str, Any]] = []
        try:
            title_slug = job_title.lower().replace(" ", "-")
            loc_slug = location.lower().replace(" ", "-") if location.lower() != "india" else ""
            url = f"{self._BASE_URL}/{title_slug}-jobs"
            if loc_slug:
                url += f"-in-{loc_slug}"
            if page > 1:
                url += f"-{page}"

            html = await client.get(url)
            soup = BeautifulSoup(html, "lxml")
            cards = soup.find_all("article", class_=re.compile(r"jobTuple|job-tuple"))

            for card in cards:
                try:
                    title_el = card.find([" a", "h2"], class_=re.compile(r"title|jobTitle"))
                    title = title_el.get_text(strip=True) if title_el else ""
                    if not title:
                        continue

                    company_el = card.find([" a", "span"], class_=re.compile(r"companyInfo|company"))
                    company = company_el.get_text(strip=True) if company_el else ""

                    loc_el = card.find(["li", "span"], class_=re.compile(r"location|loc"))
                    loc = loc_el.get_text(strip=True) if loc_el else location

                    link_el = card.find("a", href=re.compile(r"naukri.com"))
                    job_url = link_el["href"] if link_el else ""

                    results.append({
                        "title": title,
                        "company": company,
                        "location": loc,
                        "salary": "",
                        "description": f"{title} position at {company}",
                        "url": job_url,
                        "source": "Naukri",
                        "skills": [],
                        "posting_date": "",
                        "remote_option": "",
                        "visa_sponsorship": "",
                    })
                except Exception:
                    continue
        except Exception as e:
            logger.warning("Naukri HTML fallback page %d failed: %s", page, e)
        return results

    def _parse_api_job(self, job_raw: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            title = job_raw.get("title", "")
            if not title:
                return None

            company = job_raw.get("companyName", "")
            location_list = job_raw.get("placeholders", [])
            location_str = ", ".join(
                [p.get("label", "") for p in location_list if p.get("type") == "location"]
            )
            salary_list = [p for p in location_list if p.get("type") == "salary"]
            salary = salary_list[0].get("label", "") if salary_list else ""

            exp_list = [p for p in location_list if p.get("type") == "experience"]
            experience = exp_list[0].get("label", "") if exp_list else ""

            skills_raw = job_raw.get("tagsAndSkills", "")
            skills = [s.strip() for s in skills_raw.split(",")] if skills_raw else []

            job_id = job_raw.get("jobId", "")
            url = (
                f"https://www.naukri.com/job-listings-{job_id}"
                if job_id
                else job_raw.get("jdURL", "")
            )
            description = job_raw.get("jobDescription", "")
            posted_date = job_raw.get("modifiedOn", "") or job_raw.get("footerPlaceholderLabel", "")

            return {
                "title": title,
                "company": company,
                "location": location_str or "India",
                "salary": salary,
                "description": description[:500] if description else f"{title} at {company}",
                "url": url,
                "source": "Naukri",
                "skills": skills[:10],
                "posting_date": posted_date,
                "remote_option": "Remote" if "remote" in location_str.lower() else "",
                "visa_sponsorship": "",
                "experience_required": experience,
            }
        except Exception as e:
            logger.debug("Naukri job parse error: %s", e)
            return None
