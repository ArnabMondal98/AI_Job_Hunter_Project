"""
Enhanced Job Matcher — multi-factor scoring for Data Analyst candidate profile.
Factors: skills match, experience match, location match, visa sponsorship, salary alignment.
Score range: 0–100 with detailed explanation.
"""
import re
import json
import logging
from typing import Type, Dict, Any, List, Tuple

from pydantic import BaseModel, Field
from crewai.tools import BaseTool

logger = logging.getLogger(__name__)


class JobMatcherInput(BaseModel):
    job_description: str = Field(..., description="The full job description text to analyze")
    job_title: str = Field(..., description="The job title for the position")
    job_location: str = Field(default="", description="Job location for location-match scoring")
    salary_info: str = Field(default="", description="Salary/compensation info if available")
    visa_sponsorship: str = Field(default="", description="Visa sponsorship info from the listing")
    action: str = Field(
        default="calculate_match_score",
        description="Action: 'calculate_match_score', 'batch_score_jobs', or 'generate_detailed_report'"
    )
    jobs_list: List[Dict[str, str]] = Field(
        default_factory=list,
        description="List of jobs for batch scoring"
    )


class JobMatcherTool(BaseTool):
    """
    Enhanced job-candidate matcher with 5-factor scoring:
    1. Skills match (35 pts)
    2. Experience alignment (20 pts)
    3. Location preference (20 pts)
    4. Visa sponsorship (15 pts)
    5. Salary alignment (10 pts)
    Total: 100 pts
    """

    name: str = "job_matcher_tool"
    description: str = (
        "Calculates a comprehensive 0–100 compatibility score between a Data Analyst candidate "
        "(Arnab Mondal: 4+ yrs, SQL/Python/Power BI/Tableau/Excel) and job descriptions. "
        "Scores 5 factors: skills match, experience, location, visa sponsorship, salary. "
        "Returns score with detailed breakdown and actionable explanation."
    )
    args_schema: Type[BaseModel] = JobMatcherInput

    # Candidate profile — used for scoring
    _candidate: Dict[str, Any] = {
        "name": "Arnab Mondal",
        "experience_years": 4,
        "preferred_locations": ["india", "bangalore", "mumbai", "hyderabad", "delhi", "pune",
                                 "remote", "germany", "netherlands", "canada"],
        "target_salary_inr_lpa": (10, 25),  # 10–25 LPA range
        "needs_visa_sponsorship": True,  # For international roles
        "core_skills": {
            "sql": ["sql", "mysql", "postgresql", "postgres", "oracle sql", "sql server",
                    "t-sql", "plsql", "sqlite", "nosql", "database"],
            "python": ["python", "pandas", "numpy", "pyspark", "jupyter", "python scripting",
                       "python analytics", "python programming"],
            "powerbi": ["power bi", "powerbi", "ms power bi", "dax", "power query",
                        "pbix", "microsoft power bi"],
            "tableau": ["tableau", "tableau desktop", "tableau server", "tableau public",
                        "tableau prep"],
            "excel": ["excel", "advanced excel", "ms excel", "microsoft excel", "vlookup",
                      "pivot table", "pivot tables", "excel formulas"],
            "data_viz": ["data visualization", "data visualisation", "data analysis",
                         "analytics", "statistical analysis", "business intelligence",
                         "reporting", "dashboards", "kpi", "business analytics"],
            "etl": ["etl", "data pipeline", "data pipelines", "extract transform load",
                    "data integration", "data warehousing", "data warehouse", "ssis",
                    "data processing", "data ingestion"],
            "cloud": ["azure", "azure databricks", "databricks", "aws", "gcp",
                      "cloud", "big data", "spark"],
        },
    }

    def _run(
        self,
        job_description: str,
        job_title: str,
        job_location: str = "",
        salary_info: str = "",
        visa_sponsorship: str = "",
        action: str = "calculate_match_score",
        jobs_list: List[Dict[str, str]] = None,
    ) -> str:
        try:
            if jobs_list is None:
                jobs_list = []

            if action == "batch_score_jobs" and jobs_list:
                return self._batch_score_jobs(jobs_list)
            elif action == "generate_detailed_report":
                return self._generate_detailed_report(
                    job_description, job_title, job_location, salary_info, visa_sponsorship
                )
            else:
                return self._calculate_match_score(
                    job_description, job_title, job_location, salary_info, visa_sponsorship
                )
        except Exception as e:
            logger.error("JobMatcherTool error: %s", e)
            return json.dumps({"error": str(e), "match_score": 0})

    # ------------------------------------------------------------------
    # Core scorer
    # ------------------------------------------------------------------

    def _calculate_match_score(
        self,
        job_description: str,
        job_title: str,
        job_location: str = "",
        salary_info: str = "",
        visa_sponsorship: str = "",
    ) -> str:
        text = f"{job_description} {job_title}".lower()

        breakdown: Dict[str, Any] = {}
        total = 0

        # ── Factor 1: Skills Match (35 pts) ──────────────────────────
        skills_score, skills_detail = self._score_skills(text)
        breakdown["skills_match"] = {
            "score": skills_score,
            "max": 35,
            "matched_skills": skills_detail["matched"],
            "missing_skills": skills_detail["missing"],
        }
        total += skills_score

        # ── Factor 2: Experience Alignment (20 pts) ──────────────────
        exp_score, exp_detail = self._score_experience(job_description)
        breakdown["experience_match"] = {
            "score": exp_score,
            "max": 20,
            "detail": exp_detail,
        }
        total += exp_score

        # ── Factor 3: Location Match (20 pts) ────────────────────────
        loc_score, loc_detail = self._score_location(job_location or job_description)
        breakdown["location_match"] = {
            "score": loc_score,
            "max": 20,
            "detail": loc_detail,
        }
        total += loc_score

        # ── Factor 4: Visa Sponsorship (15 pts) ──────────────────────
        visa_score, visa_detail = self._score_visa(visa_sponsorship or job_description)
        breakdown["visa_sponsorship"] = {
            "score": visa_score,
            "max": 15,
            "detail": visa_detail,
        }
        total += visa_score

        # ── Factor 5: Salary Alignment (10 pts) ──────────────────────
        salary_score, salary_detail = self._score_salary(salary_info or job_description)
        breakdown["salary_alignment"] = {
            "score": salary_score,
            "max": 10,
            "detail": salary_detail,
        }
        total += salary_score

        total = min(total, 100)

        return json.dumps({
            "job_title": job_title,
            "total_match_score": total,
            "match_percentage": f"{total}%",
            "match_level": self._get_match_level(total),
            "breakdown": breakdown,
            "recommendation": self._get_recommendation(total, breakdown),
        }, indent=2)

    # ------------------------------------------------------------------
    # Factor scorers
    # ------------------------------------------------------------------

    def _score_skills(self, text: str) -> Tuple[int, Dict[str, List[str]]]:
        """Score skills match out of 35 points."""
        skill_weights = {
            "sql": 8,
            "python": 7,
            "powerbi": 6,
            "tableau": 5,
            "data_viz": 4,
            "excel": 3,
            "etl": 1,
            "cloud": 1,
        }

        matched = []
        missing = []
        score = 0

        for skill_key, weight in skill_weights.items():
            keywords = self._candidate["core_skills"][skill_key]
            if any(kw in text for kw in keywords):
                matched.append(skill_key.upper())
                score += weight
            else:
                missing.append(skill_key.upper())

        return min(score, 35), {"matched": matched, "missing": missing}

    def _score_experience(self, description: str) -> Tuple[int, str]:
        """Score experience alignment out of 20 points."""
        candidate_years = self._candidate["experience_years"]  # 4 years

        patterns = [
            r"(\d+)\s*\+?\s*years?\s+(?:of\s+)?experience",
            r"(\d+)\s*-\s*(\d+)\s+years?\s+(?:of\s+)?experience",
            r"minimum\s+(\d+)\s+years?",
            r"at\s+least\s+(\d+)\s+years?",
        ]

        years_required: List[int] = []
        for pat in patterns:
            for match in re.finditer(pat, description.lower()):
                try:
                    years_required.append(int(match.group(1)))
                except Exception:
                    continue

        if not years_required:
            return 15, "No specific experience requirement — reasonable fit assumed"

        min_required = min(years_required)

        if min_required <= candidate_years:
            if min_required <= 2:
                return 20, f"Candidate over-qualified ({min_required} yrs req, {candidate_years} yrs exp)"
            return 20, f"Experience matches ({min_required} yrs req, {candidate_years} yrs exp)"
        elif min_required <= candidate_years + 1:
            return 12, f"Slightly under ({min_required} yrs req, {candidate_years} yrs exp)"
        else:
            return 5, f"Under-qualified ({min_required} yrs req, {candidate_years} yrs exp)"

    def _score_location(self, location_text: str) -> Tuple[int, str]:
        """Score location preference out of 20 points."""
        loc_lower = location_text.lower()
        preferred = self._candidate["preferred_locations"]

        # Remote is best
        if any(r in loc_lower for r in ["remote", "work from home", "wfh", "anywhere"]):
            return 20, "Remote position — ideal"

        # Preferred locations
        matched_locs = [loc for loc in preferred if loc in loc_lower]
        if matched_locs:
            return 18, f"Preferred location matched: {matched_locs[0]}"

        # India generally
        if "india" in loc_lower:
            return 15, "India location — acceptable"

        # International
        intl = ["germany", "netherlands", "canada", "uk", "usa", "us", "europe", "singapore"]
        if any(c in loc_lower for c in intl):
            return 12, "International location — requires relocation/visa"

        return 8, "Location not clearly matched to preferences"

    def _score_visa(self, text: str) -> Tuple[int, str]:
        """Score visa sponsorship likelihood out of 15 points."""
        text_lower = text.lower()

        # Explicit sponsorship offered
        strong_positive = [
            "visa sponsorship", "will sponsor", "sponsorship provided",
            "sponsoring visa", "immigration support", "relocation support",
            "work permit", "eu blue card", "h1b"
        ]
        if any(kw in text_lower for kw in strong_positive):
            return 15, "Explicit visa sponsorship mentioned"

        # Positive signals
        medium_positive = [
            "international candidates", "relocation assistance", "global talent",
            "diverse workforce", "sponsorship available", "work authorization"
        ]
        if any(kw in text_lower for kw in medium_positive):
            return 10, "Possible sponsorship — positive signals detected"

        # Indian/domestic job — no sponsorship needed
        if any(loc in text_lower for loc in ["india", "bangalore", "mumbai", "hyderabad"]):
            return 15, "Domestic India role — no visa required"

        # Negative signals
        no_sponsor = ["must be authorized", "no sponsorship", "citizens only", "permanent resident only"]
        if any(kw in text_lower for kw in no_sponsor):
            return 0, "No sponsorship available — role not accessible"

        return 7, "Visa/sponsorship status unclear"

    def _score_salary(self, text: str) -> Tuple[int, str]:
        """Score salary alignment out of 10 points."""
        # Look for INR salary (LPA)
        inr_patterns = [
            r"(\d+)\s*(?:lpa|l\.p\.a|lakhs?)\s*(?:to|-|–)?\s*(\d+)?\s*(?:lpa|l\.p\.a|lakhs?)?",
            r"inr\s*(\d+)[,\s]*(\d+)?",
        ]

        for pat in inr_patterns:
            m = re.search(pat, text.lower())
            if m:
                try:
                    low = int(m.group(1))
                    high = int(m.group(2)) if m.group(2) else low
                    candidate_low, candidate_high = self._candidate["target_salary_inr_lpa"]

                    if low >= candidate_low and high <= candidate_high * 1.5:
                        return 10, f"Salary aligned ({low}–{high} LPA in target range)"
                    elif high >= candidate_low:
                        return 7, f"Salary partially aligned ({low}–{high} LPA)"
                    else:
                        return 3, f"Salary below target ({low}–{high} LPA)"
                except Exception:
                    continue

        # No salary info — neutral
        if not text.strip():
            return 5, "No salary information provided"

        return 5, "Salary information not clearly stated"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_match_level(self, score: int) -> str:
        if score >= 85:
            return "Excellent Match"
        elif score >= 75:
            return "Very Good Match"
        elif score >= 65:
            return "Good Match"
        elif score >= 50:
            return "Fair Match"
        else:
            return "Poor Match — consider skipping"

    def _get_recommendation(self, score: int, breakdown: Dict) -> str:
        if score >= 85:
            return "Apply immediately — strong alignment across all factors"
        elif score >= 75:
            return "Apply with confidence — good match, tailor resume for missing skills"
        elif score >= 65:
            return "Apply cautiously — address skill gaps in cover letter"
        elif score >= 50:
            return "Apply only if no better options — significant gaps exist"
        else:
            return "Skip — poor alignment, would waste application effort"

    def _generate_detailed_report(
        self, job_description: str, job_title: str,
        job_location: str, salary_info: str, visa_sponsorship: str
    ) -> str:
        base = json.loads(self._calculate_match_score(
            job_description, job_title, job_location, salary_info, visa_sponsorship
        ))

        # Add keywords found
        text = f"{job_description} {job_title}".lower()
        found_keywords: Dict[str, List[str]] = {}
        for skill_key, keywords in self._candidate["core_skills"].items():
            found = [kw for kw in keywords if kw in text]
            if found:
                found_keywords[skill_key] = found

        base["found_keywords"] = found_keywords
        base["candidate_profile"] = {
            "name": self._candidate["name"],
            "experience": f"{self._candidate['experience_years']}+ years",
            "key_skills": list(self._candidate["core_skills"].keys()),
        }

        return json.dumps(base, indent=2)

    def _batch_score_jobs(self, jobs_list: List[Dict[str, str]]) -> str:
        results = []
        for job in jobs_list:
            desc = job.get("job_description", job.get("description", ""))
            title = job.get("job_title", job.get("title", "Unknown"))
            location = job.get("location", "")
            salary = job.get("salary", "")
            visa = job.get("visa_sponsorship", "")

            if desc or title:
                scored = json.loads(self._calculate_match_score(desc, title, location, salary, visa))
                results.append({
                    "job_title": title,
                    "company": job.get("company", ""),
                    "match_score": scored["total_match_score"],
                    "match_level": scored["match_level"],
                    "recommendation": scored["recommendation"],
                })

        results.sort(key=lambda x: x["match_score"], reverse=True)

        return json.dumps({
            "total_jobs_scored": len(results),
            "ranked_jobs": results,
            "summary": {
                "excellent_matches": len([r for r in results if r["match_score"] >= 85]),
                "good_matches": len([r for r in results if 75 <= r["match_score"] < 85]),
                "average_score": round(sum(r["match_score"] for r in results) / len(results), 1) if results else 0,
            }
        }, indent=2)
