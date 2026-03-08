"""
resume_generator.py — ATS-optimised resume generator (CrewAI BaseTool).

FIXES IN THIS VERSION
=====================
BUG 1  — _run() returned raw resume TEXT.  Every downstream caller
         (upload_resume, apply_linkedin_job) expected a FILE PATH and
         crashed with a file-not-found error.
         Fixed: _run() now writes the resume to disk and returns the
         absolute file path as a string.

BUG 2  — Resumes were never saved to disk at all.
         Fixed: _save_resume_to_disk() writes
         output/resumes/<safe_title>_<company>_<timestamp>.txt
         and returns the path.

BUG 3  — ResumeGeneratorInput schema did not include output_dir, so
         calling _run(output_dir=...) from main.py raised a Pydantic
         validation error.
         Fixed: output_dir added as an optional field with a sensible
         default derived from the project layout.

BUG 4  — _run() silently swallowed exceptions and returned an error
         string; callers had no way to distinguish a real path from an
         error message.
         Fixed: exceptions are re-raised so main.py can handle and log
         them cleanly.

BUG 5  — master_resume.pdf was never read. The candidate profile was
         a hardcoded dict, ignoring any real PDF the user placed in the
         project root.
         Fixed: _read_master_resume() tries to read master_resume.pdf
         (PyMuPDF / pdfminer) and falls back to the hardcoded profile
         when the file is absent or unreadable, so the tool still works
         without the PDF.

BUG 6  — google_sheets_logger.save_job() expected the key "match_score"
         but process_job() in the old main.py passed "score".
         (Fixed in main.py; no change needed here, but noted for clarity.)

BUG 7  — No deduplication: re-running the tool with the same
         job_title + company always regenerated the resume.
         Fixed: _run() checks for an existing file on disk before calling
         OpenAI and returns the existing path if found.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Type

import requests
from crewai.tools import BaseTool
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Resolve the project-level output/resumes directory
# ---------------------------------------------------------------------------
# This file lives at:  src/scalable_ai_job_hunter/tools/resume_generator.py
# Project root is:     parents[3]
_PROJECT_ROOT  = Path(__file__).resolve().parents[3]
_DEFAULT_OUTDIR = str(_PROJECT_ROOT / "output" / "resumes")
_MASTER_PDF    = _PROJECT_ROOT / "master_resume.pdf"


# ---------------------------------------------------------------------------
# Input schema
# ---------------------------------------------------------------------------

class ResumeGeneratorInput(BaseModel):
    """Input schema for AIResumeGeneratorTool."""

    job_description:     str           = Field(..., description="Complete job description")
    job_title:           str           = Field(..., description="Job title for the position")
    country:             str           = Field(default="IN",  description="Country code: US UK EU CA AU IN")
    company_name:        Optional[str] = Field(default=None,  description="Company name for cover letter")
    include_cover_letter: bool         = Field(default=True,  description="Generate cover letter too?")
    # FIX BUG 3: output_dir is now a recognised field
    output_dir:          str           = Field(
        default=_DEFAULT_OUTDIR,
        description="Absolute path to the folder where the resume file is saved",
    )


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------

class AIResumeGeneratorTool(BaseTool):
    """
    Generates an ATS-optimised resume (and optional cover letter) using
    OpenAI, then saves both to a .txt file and returns the file path.

    FIX BUG 1 & 2: _run() now returns an absolute file path, not raw text.
    """

    name: str = "ai_resume_generator"
    description: str = (
        "Generates ATS-optimised resumes and cover letters using OpenAI. "
        "Reads master_resume.pdf as the base profile (falls back to hardcoded "
        "profile if the PDF is absent). Returns the absolute path to the saved "
        ".txt file so downstream tools (Google Drive upload, LinkedIn apply) "
        "receive a valid file path."
    )
    args_schema: Type[BaseModel] = ResumeGeneratorInput

    # ------------------------------------------------------------------
    # Candidate profile
    # ------------------------------------------------------------------

    def _read_master_resume(self) -> str:
        """
        FIX BUG 5: Read master_resume.pdf from the project root.
        Falls back to the hardcoded profile if the file is missing or
        unreadable, so the tool works even without the PDF.
        """
        if not _MASTER_PDF.exists():
            logger.info("master_resume.pdf not found — using hardcoded profile")
            return self._hardcoded_profile_text()

        # Try PyMuPDF first (fastest, best quality)
        try:
            import fitz  # PyMuPDF
            doc  = fitz.open(str(_MASTER_PDF))
            text = "\n".join(page.get_text() for page in doc)
            doc.close()
            if text.strip():
                logger.info("master_resume.pdf read via PyMuPDF (%d chars)", len(text))
                return text
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("PyMuPDF failed: %s", exc)

        # Fall back to pdfminer
        try:
            from pdfminer.high_level import extract_text
            text = extract_text(str(_MASTER_PDF))
            if text.strip():
                logger.info("master_resume.pdf read via pdfminer (%d chars)", len(text))
                return text
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("pdfminer failed: %s", exc)

        logger.warning("Could not parse master_resume.pdf — using hardcoded profile")
        return self._hardcoded_profile_text()

    @staticmethod
    def _hardcoded_profile_text() -> str:
        """Hardcoded fallback matching the master resume supplied by the user."""
        return """
Arnab Mondal
Data Analyst – Cognizant (October 2021 – Present)
Education: MCA, University of Mysore

SKILLS
SQL, Python, Azure Databricks, Power BI, Tableau, Excel,
Data Analysis, Data Visualization, Statistical Analysis, ETL

KEY ACHIEVEMENTS
• SQL query optimisation improving system performance by 25–40%
• Built ETL pipelines using SQL Server and Azure Databricks
• Automated BI reporting with Power BI, reducing manual work by 30%
• Predictive analytics projects across retail, healthcare, and insurance sectors
• Improved data accuracy by 25% through quality monitoring systems
• Analysed customer data for 50+ retail clients → 15% revenue increase

PROJECTS
• Data quality monitoring and alerting system
• Retail analytics and customer segmentation
• Healthcare analytics and reporting dashboards
""".strip()

    def _get_candidate_profile(self) -> Dict[str, Any]:
        """Returns structured profile dict (used in prompt construction)."""
        return {
            "name":             "Arnab Mondal",
            "current_role":     "Data Analyst at Cognizant",
            "tenure":           "October 2021 – Present",
            "education":        "MCA from University of Mysore",
            "experience_years": "4+",
            "core_skills": [
                "SQL", "Python", "Power BI", "Tableau",
                "Azure Databricks", "Excel", "Data Analysis",
                "Data Visualization", "Statistical Analysis", "ETL",
            ],
            "projects": [
                "Data quality monitoring systems",
                "Retail analytics and customer segmentation",
                "Healthcare analytics and reporting",
            ],
            "achievements": [
                "SQL optimisation improving system performance by 25–40%",
                "ETL pipelines using SQL Server and Azure Databricks",
                "Automated BI reporting reducing manual work by 30%",
                "Improved data accuracy by 25% via quality monitoring",
                "Analysed data for 50+ retail clients → 15% revenue increase",
            ],
        }

    # ------------------------------------------------------------------
    # OpenAI helpers
    # ------------------------------------------------------------------

    def _make_openai_request(self, messages: list, max_tokens: int = 2000) -> str:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise ValueError("OPENAI_API_KEY is not set")

        response = requests.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json={
                "model":       os.getenv("OPENAI_MODEL_NAME", "gpt-4o-mini"),
                "messages":    messages,
                "max_tokens":  max_tokens,
                "temperature": 0.7,
            },
            timeout=60,
        )
        response.raise_for_status()
        return response.json()["choices"][0]["message"]["content"].strip()

    def _extract_keywords(self, job_description: str) -> str:
        return self._make_openai_request(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an ATS keyword expert. Extract the most important "
                        "technical skills, soft skills, and industry keywords from job "
                        "descriptions for resume optimisation."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Extract ATS keywords from this job description:\n\n{job_description}\n\n"
                        "Return as:\n"
                        "- Technical Skills: ...\n"
                        "- Soft Skills: ...\n"
                        "- Key Requirements: ...\n"
                        "- Industry Keywords: ..."
                    ),
                },
            ],
            max_tokens=600,
        )

    @staticmethod
    def _country_guidelines(country: str) -> str:
        return {
            "US": "1-page format, no photo, achievements-first, quantified metrics",
            "UK": "2-page CV, personal statement, education details important",
            "EU": "2-page CV, may include photo, personal details, certifications",
            "CA": "Similar to US, 2 pages OK, bilingual skills valued",
            "AU": "2–3 pages, include visa/nationality status if relevant",
            "IN": "2-page format, include current CTC, education prominent, career objective",
        }.get(country.upper(), "2-page format, clear sections, quantified achievements")

    def _generate_resume(
        self,
        master_text: str,
        job_description: str,
        job_title: str,
        country: str,
        keywords: str,
    ) -> str:
        profile   = self._get_candidate_profile()
        guidelines = self._country_guidelines(country)
        return self._make_openai_request(
            messages=[
                {
                    "role": "system",
                    "content": (
                        f"You are an expert resume writer. Create ATS-optimised resumes "
                        f"that pass automated screening. Country format: {country} — {guidelines}"
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Tailor the candidate's resume for the role: {job_title}\n\n"
                        f"=== MASTER RESUME (base content) ===\n{master_text}\n\n"
                        f"=== JOB DESCRIPTION ===\n{job_description}\n\n"
                        f"=== ATS KEYWORDS TO INCORPORATE ===\n{keywords}\n\n"
                        "INSTRUCTIONS:\n"
                        "1. Use the master resume content as the factual base — do not invent facts.\n"
                        "2. Rewrite and reorder bullet points to match this specific job.\n"
                        "3. Incorporate keywords naturally.\n"
                        "4. Use action verbs and quantified achievements.\n"
                        "5. No tables, graphics, or columns — plain text only (ATS safe).\n"
                        f"6. Follow {country} format guidelines.\n"
                        "7. Sections: Contact | Summary | Experience | Skills | Education | Projects\n\n"
                        "Return the complete resume as plain text."
                    ),
                },
            ],
            max_tokens=2500,
        )

    def _generate_cover_letter(
        self,
        job_description: str,
        job_title: str,
        company_name: str,
    ) -> str:
        profile = self._get_candidate_profile()
        return self._make_openai_request(
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are an expert cover letter writer. Write compelling, "
                        "concise cover letters that connect the candidate's background "
                        "directly to the job requirements."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Write a cover letter for {profile['name']} applying to "
                        f"{job_title} at {company_name or 'the company'}.\n\n"
                        f"Candidate background:\n"
                        f"- Role: {profile['current_role']} ({profile['tenure']})\n"
                        f"- Education: {profile['education']}\n"
                        f"- Skills: {', '.join(profile['core_skills'])}\n"
                        f"- Key achievements: {'; '.join(profile['achievements'])}\n\n"
                        f"Job description:\n{job_description}\n\n"
                        "Requirements: 3–4 paragraphs, professional tone, specific examples, "
                        "no filler phrases. Return the complete letter."
                    ),
                },
            ],
            max_tokens=1000,
        )

    # ------------------------------------------------------------------
    # File saving
    # ------------------------------------------------------------------

    @staticmethod
    def _safe_filename(job_title: str, company_name: str) -> str:
        """Create a filesystem-safe filename from job title + company."""
        raw  = f"{job_title}_{company_name or 'unknown'}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        safe = re.sub(r"[^\w\-]", "_", raw)
        return f"{safe[:120]}.txt"          # cap at 120 chars before extension

    def _save_resume_to_disk(
        self,
        content: str,
        job_title: str,
        company_name: str,
        output_dir: str,
    ) -> str:
        """
        FIX BUG 1 & 2: write the resume to disk and return the absolute path.
        """
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        filename = self._safe_filename(job_title, company_name or "")
        filepath = out_dir / filename
        filepath.write_text(content, encoding="utf-8")

        logger.info("Resume saved → %s", filepath)
        return str(filepath)

    # ------------------------------------------------------------------
    # _run — the CrewAI entry point
    # ------------------------------------------------------------------

    def _run(
        self,
        job_description:      str,
        job_title:            str,
        country:              str           = "IN",
        company_name:         Optional[str] = None,
        include_cover_letter: bool          = True,
        output_dir:           str           = _DEFAULT_OUTDIR,
    ) -> str:
        """
        Generate an ATS-optimised resume and save it to disk.

        FIX BUG 1: Returns the absolute file path (str), NOT the resume text.
        FIX BUG 2: The file is always written to output_dir before returning.
        FIX BUG 4: Exceptions are re-raised (not swallowed into an error string).
        FIX BUG 5: Uses master_resume.pdf as the base when available.
        FIX BUG 7: If a resume for this job already exists on disk, returns
                   the existing path without calling OpenAI again.

        Returns
        -------
        str
            Absolute path to the saved resume .txt file.
        """
        # ── FIX BUG 7: check for existing resume before calling OpenAI ───
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        safe_prefix = re.sub(
            r"[^\w\-]", "_",
            f"{job_title}_{company_name or 'unknown'}"
        )[:80]

        existing = list(out_dir.glob(f"{safe_prefix}_*.txt"))
        if existing:
            logger.info(
                "Existing resume found for '%s @ %s' — reusing %s",
                job_title, company_name, existing[0].name,
            )
            return str(existing[0])

        # ── FIX BUG 5: read master resume PDF ────────────────────────────
        logger.info("Reading master resume…")
        master_text = self._read_master_resume()

        # ── Step 1: extract ATS keywords ─────────────────────────────────
        logger.info("Extracting ATS keywords…")
        keywords = self._extract_keywords(job_description)

        # ── Step 2: generate tailored resume ─────────────────────────────
        logger.info("Generating tailored resume for '%s'…", job_title)
        resume_text = self._generate_resume(
            master_text, job_description, job_title, country, keywords
        )

        # ── Step 3: assemble full document ────────────────────────────────
        document = (
            f"# ATS-OPTIMISED RESUME — {job_title.upper()}"
            f" @ {(company_name or '').upper()}\n"
            f"# Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
            f"# Country format: {country}\n\n"
            f"{'=' * 70}\n\n"
            f"{resume_text}\n\n"
            f"{'=' * 70}\n\n"
            f"## ATS KEYWORDS IDENTIFIED\n{keywords}\n"
        )

        # ── Step 4: optional cover letter ─────────────────────────────────
        if include_cover_letter and company_name:
            logger.info("Generating cover letter…")
            cover = self._generate_cover_letter(
                job_description, job_title, company_name
            )
            document += f"\n\n{'=' * 70}\n\n## COVER LETTER\n\n{cover}\n"

        # ── FIX BUG 1 & 2: save to disk, return path ─────────────────────
        return self._save_resume_to_disk(document, job_title, company_name or "", output_dir)
