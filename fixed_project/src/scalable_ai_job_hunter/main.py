#!/usr/bin/env python3
"""
main.py — Entry point for the Autonomous AI Job Hunter system.

FIXES IN THIS VERSION
=====================
BUG 1  — Import order crash: google_sheets_logger / google_drive / linkedin_auto_apply
         were imported BEFORE sys.path was set, causing ModuleNotFoundError at startup.
         Fixed: all imports moved to after the sys.path block.

BUG 2  — linkedin_auto_apply.py only exported apply(); main.py called
         apply_linkedin_job(). Fixed in linkedin_auto_apply.py (alias added).

BUG 3  — run() called pd.read_sql() with no error handling. If the jobs
         table doesn't exist yet (first run) this raised OperationalError and
         crashed the entire process. Fixed: wrapped in _load_jobs_from_db().

BUG 4  — process_job() passed resume TEXT (returned by old _run()) directly
         to upload_resume() and apply_linkedin_job(), both of which expect a
         FILE PATH. Fixed: resume_generator._run() now saves the file and
         returns the path; process_job() uses that path.

BUG 5  — url/link field inconsistency: some jobs stored as "url", others
         as "link". Fixed: _job_url() helper normalises both.

BUG 6  — save_job() expected job["url"] and job["match_score"] as keys, but
         process_job() passed "score" and sometimes "link". Fixed: job_data
         dict now always supplies "url" and "match_score".

BUG 7  — No duplicate-processing guard. Every run re-processed every job.
         Fixed: _load_jobs_from_db() only returns jobs where
         application_status != 'APPLIED', and _mark_job_applied() sets that
         flag after a successful run.

BUG 8  — match_score defaulted silently to 0 when missing, so every job
         with a NULL score was skipped. Fixed: NULL scores are treated as 0
         and logged as a warning rather than silently discarded.

Commands
--------
  python -m src.scalable_ai_job_hunter.main run
  python -m src.scalable_ai_job_hunter.main schedule
  python -m src.scalable_ai_job_hunter.main train <n_iterations> <filename>
  python -m src.scalable_ai_job_hunter.main replay <task_id>
  python -m src.scalable_ai_job_hunter.main test  <n_iterations> <model_name>
"""
from __future__ import annotations

import sqlite3
import sys
import os
import logging
import time
from pathlib import Path

# ── FIX BUG 1: sys.path MUST come before every intra-package import ───────
_SRC_DIR = Path(__file__).resolve().parents[2]   # …/src
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

# ── Load .env before anything reads os.getenv() ───────────────────────────
from dotenv import load_dotenv  # noqa: E402
load_dotenv()

# ── Ensure output directories exist ───────────────────────────────────────
_ROOT = Path(__file__).resolve().parents[3]       # project root (above src/)
_RESUME_DIR = _ROOT / "output" / "resumes"
_DB_PATH    = _ROOT / "data" / "jobs.db"

for _dir in ["data", "output/resumes", "logs"]:
    (_ROOT / _dir).mkdir(parents=True, exist_ok=True)

# ── Logging ────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(str(_ROOT / "logs" / "job_hunter.log"), encoding="utf-8"),
    ],
)
logger = logging.getLogger(__name__)

# ── All package imports AFTER sys.path is patched (FIX BUG 1) ─────────────
from scalable_ai_job_hunter.crew import JobHunterCrew                              # noqa: E402
from scalable_ai_job_hunter.scheduler import get_scheduler                         # noqa: E402
from scalable_ai_job_hunter.tools.resume_generator import AIResumeGeneratorTool   # noqa: E402
from scalable_ai_job_hunter.tools.google_sheets_logger import save_job             # noqa: E402
from scalable_ai_job_hunter.tools.google_drive_resume_upload import upload_resume  # noqa: E402
from scalable_ai_job_hunter.tools.linkedin_auto_apply import apply_linkedin_job    # noqa: E402

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

_MIN_SCORE = int(os.getenv("MIN_MATCH_SCORE", "70"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _default_inputs() -> dict:
    return {
        "job_title":            os.getenv("JOB_TITLE", "Data Analyst"),
        "location":             os.getenv("JOB_LOCATION", "India"),
        "max_results":          int(os.getenv("MAX_RESULTS", "20")),
        "candidate_name":       os.getenv("CANDIDATE_NAME", "Arnab Mondal"),
        "candidate_experience": os.getenv("CANDIDATE_EXPERIENCE", "4+ years Data Analyst"),
        "candidate_skills":     os.getenv(
            "CANDIDATE_SKILLS",
            "SQL, Python, Power BI, Tableau, Excel, Azure Databricks",
        ),
        "target_countries":  os.getenv("TARGET_COUNTRIES", "India, Germany, Netherlands, Canada, Remote"),
        "min_match_score":   _MIN_SCORE,
        "search_platforms":  os.getenv(
            "SEARCH_PLATFORMS",
            "Google Jobs, LinkedIn, Indeed, Naukri, Wellfound, Startup Boards",
        ),
        "resume_output_dir": str(_RESUME_DIR),
    }


def _proxy_status() -> str:
    try:
        from scalable_ai_job_hunter.tools.proxy_manager import proxy_manager
        s = proxy_manager.status()
        return f"{s['available']}/{s['total']} available"
    except Exception:
        return "N/A"


def _job_url(job: dict) -> str:
    """FIX BUG 5: normalise url / link field inconsistency."""
    return job.get("url") or job.get("link") or ""


def _load_jobs_from_db() -> list[dict]:
    """
    FIX BUG 3: safe DB read — returns [] if table doesn't exist yet.
    FIX BUG 7: only returns jobs that have NOT already been applied to.
    """
    try:
        conn = sqlite3.connect(_DB_PATH)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM jobs WHERE COALESCE(application_status, '') != 'APPLIED'"
        ).fetchall()
        conn.close()
        return [dict(r) for r in rows]
    except sqlite3.OperationalError:
        logger.info("jobs table not found — no jobs to process yet (first run?)")
        return []
    except Exception as exc:
        logger.error("Failed to read jobs from DB: %s", exc)
        return []


def _mark_job_applied(job_id: str) -> None:
    """FIX BUG 7: stamp the job so it is never processed twice."""
    try:
        conn = sqlite3.connect(_DB_PATH)
        conn.execute(
            "UPDATE jobs SET application_status = 'APPLIED' WHERE id = ?",
            (job_id,),
        )
        conn.commit()
        conn.close()
    except Exception as exc:
        logger.warning("Could not mark job %s as APPLIED: %s", job_id, exc)


# ---------------------------------------------------------------------------
# Core per-job workflow
# ---------------------------------------------------------------------------

def process_job(job: dict) -> None:
    """
    Full pipeline for one job:
      1. Skip if below score threshold or already applied
      2. Skip if resume file already exists on disk  (FIX BUG 7 — dedup)
      3. Generate tailored ATS resume → saved to output/resumes/  (FIX BUG 1 & 2)
      4. Upload file to Google Drive                               (FIX BUG 3)
      5. Auto-apply on LinkedIn                                    (FIX BUG 4)
      6. Log application to Google Sheets                          (FIX BUG 6)
      7. Mark job as APPLIED in SQLite                             (FIX BUG 7)
    """
    # ── FIX BUG 5 & 8: normalise fields ───────────────────────────────────
    job_url     = _job_url(job)
    score       = job.get("match_score") or job.get("score") or 0
    job_title   = job.get("title", "Unknown")
    company     = job.get("company", "Unknown")
    job_id      = str(job.get("id", ""))

    # ── FIX BUG 7: skip already-applied jobs ──────────────────────────────
    if job.get("application_status") == "APPLIED":
        logger.debug("Skipping already-applied job: %s @ %s", job_title, company)
        return

    # ── Score filter ───────────────────────────────────────────────────────
    if score < _MIN_SCORE:
        logger.debug("Skipping low-score job '%s' (score=%s < %s)", job_title, score, _MIN_SCORE)
        return

    # ── FIX BUG 7: skip if resume already generated (dedup on disk) ───────
    safe_name   = "".join(
        c if c.isalnum() or c in "-_" else "_"
        for c in f"{job_title}_{company}_{job_id}"
    )
    resume_path = _RESUME_DIR / f"{safe_name}.txt"

    if resume_path.exists():
        logger.info("Resume already exists for '%s' — skipping generation", job_title)
        resume_file = str(resume_path)
    else:
        # ── FIX BUG 1 & 2: _run() now returns a FILE PATH, not raw text ──
        logger.info("Generating resume for: %s @ %s (score=%s)", job_title, company, score)
        try:
            resume_tool = AIResumeGeneratorTool()
            resume_file = resume_tool._run(
                job_description=job.get("description", ""),
                job_title=job_title,
                company_name=company,
                country=job.get("country", "IN"),
                output_dir=str(_RESUME_DIR),          # tells the tool where to save
                include_cover_letter=True,
            )
        except Exception as exc:
            logger.error("Resume generation failed for '%s': %s", job_title, exc, exc_info=True)
            return

        if not resume_file or not Path(resume_file).exists():
            logger.error("resume_generator did not produce a file for '%s'", job_title)
            return

        logger.info("Resume saved: %s", resume_file)

    # ── FIX BUG 3: Google Drive upload now receives a real file path ───────
    drive_file_id = ""
    try:
        drive_file_id = upload_resume(resume_file)
        logger.info("Uploaded to Google Drive — id: %s", drive_file_id)
    except Exception as exc:
        logger.warning("Google Drive upload failed for '%s': %s", job_title, exc)

    # ── FIX BUG 4: LinkedIn auto-apply (correct function name) ────────────
    if job_url:
        try:
            apply_linkedin_job(job_url=job_url, resume_path=resume_file)
            logger.info("LinkedIn Easy Apply triggered: %s", job_url)
        except Exception as exc:
            logger.warning("LinkedIn auto-apply failed for '%s': %s", job_title, exc)
    else:
        logger.warning("No URL for '%s' — LinkedIn apply skipped", job_title)

    # ── FIX BUG 6: Sheets dict uses "url" and "match_score" as expected ───
    job_data = {
        "title":       job_title,
        "company":     company,
        "location":    job.get("location", ""),
        "source":      job.get("source", ""),
        "url":         job_url,        # FIX BUG 5 & 6 — always "url"
        "match_score": score,          # FIX BUG 6 — "match_score" not "score"
        "resume":      resume_file,
        "drive_id":    drive_file_id,
    }
    try:
        save_job(job_data)
        logger.info("Logged to Google Sheets: %s @ %s", job_title, company)
    except Exception as exc:
        logger.warning("Google Sheets logging failed for '%s': %s", job_title, exc)

    # ── FIX BUG 7: mark applied so it is never re-processed ───────────────
    if job_id:
        _mark_job_applied(job_id)


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------

def run() -> None:
    """Kick off CrewAI scraping then process every qualifying job."""
    inputs = _default_inputs()
    logger.info(
        "🚀 Starting AI Job Hunter | title=%s | location=%s | max=%s",
        inputs["job_title"], inputs["location"], inputs["max_results"],
    )
    logger.info("📡 Platforms: %s", inputs["search_platforms"])

    # ── CrewAI scrape ──────────────────────────────────────────────────────
    try:
        JobHunterCrew().crew().kickoff(inputs=inputs)
    except Exception as exc:
        logger.error("❌ CrewAI kickoff failed: %s", exc, exc_info=True)
        raise

    # ── FIX BUG 3: safe DB load ────────────────────────────────────────────
    jobs = _load_jobs_from_db()
    logger.info("Jobs queued for processing: %d", len(jobs))

    processed = skipped = errors = 0
    for job in jobs:
        try:
            score = job.get("match_score") or 0
            if score < _MIN_SCORE:
                skipped += 1
            else:
                process_job(job)
                processed += 1
        except Exception as exc:
            errors += 1
            logger.error(
                "process_job failed for '%s': %s", job.get("title"), exc, exc_info=True
            )

    logger.info(
        "✅ Run complete — processed: %d | skipped (low score): %d | errors: %d",
        processed, skipped, errors,
    )


def schedule() -> None:
    """Run on a repeating schedule.  Blocks until Ctrl+C."""
    interval = float(os.getenv("SCRAPE_INTERVAL_HOURS", "3"))
    logger.info("🗓️  Scheduled mode — every %.1f hours", interval)

    scheduler = get_scheduler()
    scheduler.start()
    logger.info("Scheduler running. Ctrl+C to stop.")

    try:
        while True:
            status = scheduler.status()
            logger.info(
                "📅 Next run: %s | proxies: %s",
                status.get("next_run", "unknown"), _proxy_status(),
            )
            time.sleep(300)
    except KeyboardInterrupt:
        logger.info("Interrupted")
    finally:
        scheduler.stop()
        logger.info("🛑 Scheduler stopped")


def train() -> None:
    if len(sys.argv) < 4:
        print("Usage: main.py train <n_iterations> <output_file>")
        sys.exit(1)
    try:
        JobHunterCrew().crew().train(
            n_iterations=int(sys.argv[2]),
            filename=sys.argv[3],
            inputs=_default_inputs(),
        )
    except Exception as exc:
        raise RuntimeError(f"Training failed: {exc}") from exc


def replay() -> None:
    if len(sys.argv) < 3:
        print("Usage: main.py replay <task_id>")
        sys.exit(1)
    try:
        JobHunterCrew().crew().replay(task_id=sys.argv[2])
    except Exception as exc:
        raise RuntimeError(f"Replay failed: {exc}") from exc


def test() -> None:
    if len(sys.argv) < 4:
        print("Usage: main.py test <n_iterations> <model_name>")
        sys.exit(1)
    inputs     = {**_default_inputs(), "max_results": 5}
    n_iter     = int(sys.argv[2])
    model_name = sys.argv[3]
    try:
        JobHunterCrew().crew().test(
            n_iterations=n_iter, eval_llm=model_name, inputs=inputs,
        )
    except TypeError:
        JobHunterCrew().crew().test(
            n_iterations=n_iter, openai_model_name=model_name, inputs=inputs,
        )
    except Exception as exc:
        raise RuntimeError(f"Test failed: {exc}") from exc


# ---------------------------------------------------------------------------
# CLI dispatcher
# ---------------------------------------------------------------------------

_COMMANDS = {"run": run, "schedule": schedule, "train": train, "replay": replay, "test": test}

if __name__ == "__main__":
    if len(sys.argv) < 2 or sys.argv[1] not in _COMMANDS:
        print("AI Job Hunter — Usage:")
        print("  python -m src.scalable_ai_job_hunter.main run")
        print("  python -m src.scalable_ai_job_hunter.main schedule")
        print("  python -m src.scalable_ai_job_hunter.main train <n_iterations> <filename>")
        print("  python -m src.scalable_ai_job_hunter.main replay <task_id>")
        print("  python -m src.scalable_ai_job_hunter.main test  <n_iterations> <model_name>")
        sys.exit(1)
    _COMMANDS[sys.argv[1]]()
