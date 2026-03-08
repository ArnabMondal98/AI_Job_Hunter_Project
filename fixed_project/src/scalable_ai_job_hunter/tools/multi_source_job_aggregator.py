"""
Multi-Source Job Aggregator.
Collects results from all scrapers, normalizes, deduplicates, and returns a unified job list.
"""
import json
import logging
import hashlib
import re
from datetime import datetime
from typing import Type, List, Dict, Any, Optional

from pydantic import BaseModel, Field
from crewai.tools import BaseTool

logger = logging.getLogger(__name__)

# Required fields in the standard job schema
JOB_SCHEMA_FIELDS = [
    "title", "company", "location", "salary", "description",
    "url", "source", "skills", "posting_date", "remote_option", "visa_sponsorship"
]


class AggregatorInput(BaseModel):
    sources_results: str = Field(
        ...,
        description=(
            "JSON string containing a list of scraper result objects. "
            "Each object should have a 'jobs' array and a 'source' field. "
            "Example: [{\"source\": \"LinkedIn\", \"jobs\": [...]}]"
        )
    )
    deduplicate: bool = Field(default=True, description="Remove duplicate jobs before returning")
    min_title_match: str = Field(
        default="",
        description="Optional keyword filter — only keep jobs whose title contains this string"
    )


class MultiSourceJobAggregator(BaseTool):
    """
    Aggregates and normalizes job data from multiple scrapers into a unified list.
    Handles deduplication, normalization, and quality filtering.
    """

    name: str = "multi_source_job_aggregator"
    description: str = (
        "Aggregates job listings from multiple scrapers (LinkedIn, Indeed, Naukri, Wellfound, "
        "Google Jobs, Startup Boards) into a single normalized, deduplicated list. "
        "Normalizes field names, fills missing fields, removes duplicates by URL+title hash, "
        "and returns a clean unified job list ready for matching and scoring."
    )
    args_schema: Type[BaseModel] = AggregatorInput

    def _run(
        self,
        sources_results: str,
        deduplicate: bool = True,
        min_title_match: str = "",
    ) -> str:
        try:
            # Parse input
            try:
                raw_data = json.loads(sources_results)
            except json.JSONDecodeError as e:
                return json.dumps({"success": False, "error": f"Invalid JSON input: {e}", "jobs": []})

            if not isinstance(raw_data, list):
                raw_data = [raw_data]

            # Collect all jobs from all sources
            all_jobs: List[Dict[str, Any]] = []
            source_stats: Dict[str, int] = {}

            for source_result in raw_data:
                if not isinstance(source_result, dict):
                    continue

                source_name = source_result.get("source", "Unknown")
                jobs_raw = source_result.get("jobs", [])

                if not isinstance(jobs_raw, list):
                    continue

                normalized = [self._normalize_job(job, source_name) for job in jobs_raw]
                normalized = [j for j in normalized if j]  # drop None

                all_jobs.extend(normalized)
                source_stats[source_name] = len(normalized)

            # Filter by title keyword if provided
            if min_title_match:
                kw = min_title_match.lower()
                all_jobs = [
                    j for j in all_jobs
                    if kw in j["title"].lower() or kw in j.get("description", "").lower()
                ]

            # Deduplicate
            if deduplicate:
                all_jobs = self._deduplicate(all_jobs)

            # Sort: prioritize jobs with more complete data
            all_jobs.sort(key=self._completeness_score, reverse=True)

            return json.dumps(
                {
                    "success": True,
                    "total_jobs": len(all_jobs),
                    "source_breakdown": source_stats,
                    "jobs": all_jobs,
                    "aggregated_at": datetime.now().isoformat(),
                },
                ensure_ascii=False,
                indent=2,
            )

        except Exception as e:
            logger.error("MultiSourceJobAggregator error: %s", e)
            return json.dumps({"success": False, "error": str(e), "jobs": []})

    def _normalize_job(self, job: Dict[str, Any], default_source: str) -> Optional[Dict[str, Any]]:
        """Normalize a raw job dict to the standard schema."""
        if not isinstance(job, dict):
            return None

        # Map common alternative field names
        title = (
            job.get("title")
            or job.get("job_title")
            or job.get("role")
            or ""
        ).strip()

        if not title:
            return None

        company = (
            job.get("company")
            or job.get("company_name")
            or job.get("employer")
            or ""
        ).strip()

        location = (
            job.get("location")
            or job.get("job_location")
            or job.get("city")
            or ""
        ).strip()

        salary = (
            job.get("salary")
            or job.get("salary_range")
            or job.get("compensation")
            or ""
        ).strip()

        description = (
            job.get("description")
            or job.get("job_description")
            or job.get("snippet")
            or f"{title} at {company}"
        ).strip()

        url = (
            job.get("url")
            or job.get("job_url")
            or job.get("job_link")
            or job.get("link")
            or ""
        ).strip()

        source = job.get("source", default_source)

        skills = job.get("skills") or job.get("required_skills") or []
        if isinstance(skills, str):
            skills = [s.strip() for s in skills.split(",") if s.strip()]

        posting_date = (
            job.get("posting_date")
            or job.get("posted_time")
            or job.get("posted_at")
            or job.get("date_posted")
            or ""
        ).strip()

        remote_option = (
            job.get("remote_option")
            or job.get("work_type")
            or job.get("job_type")
            or ""
        ).strip()

        visa_sponsorship = (
            job.get("visa_sponsorship")
            or job.get("visa")
            or ""
        ).strip()

        # Infer remote if "remote" in location
        if not remote_option and "remote" in location.lower():
            remote_option = "Remote"

        # Generate a unique ID for this job
        job_hash = self._make_hash(title, company, url)

        return {
            "id": job_hash,
            "title": title,
            "company": company,
            "location": location,
            "salary": salary,
            "description": description[:1000],  # Cap description length
            "url": url,
            "source": source,
            "skills": skills[:15],
            "posting_date": posting_date,
            "remote_option": remote_option,
            "visa_sponsorship": visa_sponsorship,
            "match_score": job.get("match_score", 0),
            "scraped_at": job.get("scraped_at", datetime.now().isoformat()),
        }

    def _make_hash(self, title: str, company: str, url: str) -> str:
        """Generate a short hash to identify a unique job."""
        raw = f"{title.lower().strip()}|{company.lower().strip()}|{url.strip()}"
        return hashlib.md5(raw.encode()).hexdigest()[:12]

    def _deduplicate(self, jobs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Remove duplicate jobs by ID hash."""
        seen: set = set()
        unique: List[Dict[str, Any]] = []
        for job in jobs:
            job_id = job.get("id", "")
            if job_id and job_id in seen:
                continue
            seen.add(job_id)
            unique.append(job)
        return unique

    def _completeness_score(self, job: Dict[str, Any]) -> int:
        """Score a job by how many fields are filled in (higher = more complete)."""
        score = 0
        if job.get("title"):
            score += 3
        if job.get("company"):
            score += 2
        if job.get("url"):
            score += 2
        if job.get("description") and len(job["description"]) > 50:
            score += 2
        if job.get("salary"):
            score += 1
        if job.get("skills"):
            score += 1
        if job.get("location"):
            score += 1
        return score
