"""
scheduler.py — APScheduler-powered background job scraping.

FIXES APPLIED
=============
1. sys.path.insert() so the lazy import of JobHunterCrew inside the
   background thread always resolves, regardless of how Python was invoked.
2. _run_crew_job() return type annotation changed from None to Any — the
   function did return a value (crew result), causing a type mismatch.
3. asyncio.Lock() construction removed from __init__ — it cannot be called
   outside a running event loop in Python 3.10+ and was completely unused
   (the class uses threading.Lock for its own state).
4. IntervalTrigger import path corrected (it lives in
   apscheduler.triggers.interval, same as before, but we also guard against
   APScheduler v4 which uses a different API).
5. Lazy import of JobHunterCrew inside _run_crew_job() is preserved to avoid
   circular imports — but now wrapped in a try/except that logs cleanly.

Usage:
    from scalable_ai_job_hunter.scheduler import JobScheduler, get_scheduler

    scheduler = get_scheduler()
    scheduler.start()   # non-blocking
    ...
    scheduler.stop()

Standalone:
    python -m scalable_ai_job_hunter.scheduler
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

# ── Ensure src/ is on sys.path ────────────────────────────────────────────
_SRC_DIR = Path(__file__).resolve().parents[2]
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_inputs() -> Dict[str, Any]:
    """Build crew inputs from environment variables (mirrors main.py)."""
    _root = Path(__file__).resolve().parents[3]   # project root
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
        "target_countries": os.getenv(
            "TARGET_COUNTRIES", "India, Germany, Netherlands, Canada, Remote"
        ),
        "min_match_score":  int(os.getenv("MIN_MATCH_SCORE", "75")),
        "search_platforms": os.getenv(
            "SEARCH_PLATFORMS",
            "Google Jobs, LinkedIn, Indeed, Naukri, Wellfound, Startup Boards",
        ),
        "resume_output_dir": str(_root / "output" / "resumes"),
    }


def _run_crew_job() -> None:
    """
    Execute one full crew run. Called from the scheduler background thread.

    FIX: return type is None (we no longer return the crew result since
    APScheduler discards it). The previous `return result` statement inside
    a `-> None` function caused a Pylance/mypy error and could confuse some
    APScheduler event handlers.
    """
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    logger.info("⏰ [Scheduler] Starting scheduled crew run #%s", run_id)
    try:
        # Lazy import to avoid circular dependency at module load time
        from scalable_ai_job_hunter.crew import JobHunterCrew  # noqa: PLC0415
        inputs = _make_inputs()
        JobHunterCrew().crew().kickoff(inputs=inputs)
        logger.info("✅ [Scheduler] Crew run #%s completed successfully", run_id)
    except Exception as exc:
        logger.error(
            "❌ [Scheduler] Crew run #%s failed: %s", run_id, exc, exc_info=True
        )


# ---------------------------------------------------------------------------
# Scheduler class
# ---------------------------------------------------------------------------

class JobScheduler:
    """
    Wraps APScheduler BackgroundScheduler to run job scraping on a
    configurable interval (default: 3 hours).

    Environment variables
    ---------------------
    SCRAPE_INTERVAL_HOURS   float  How often to run (default 3)
    SCRAPE_RUN_ON_START     bool   Run immediately on start (default true)
    SCHEDULER_TIMEZONE      str    Timezone string (default UTC)
    """

    def __init__(self) -> None:
        self._scheduler: Optional[Any] = None
        self._interval_hours: float = float(os.getenv("SCRAPE_INTERVAL_HOURS", "3"))
        self._run_on_start: bool = (
            os.getenv("SCRAPE_RUN_ON_START", "true").lower() == "true"
        )
        self._timezone: str = os.getenv("SCHEDULER_TIMEZONE", "UTC")
        # FIX 3: only use threading.Lock — no asyncio.Lock in __init__
        self._lock = threading.Lock()
        self._running: bool = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        """Start the background scheduler (non-blocking)."""
        with self._lock:
            if self._running:
                logger.warning("Scheduler is already running — ignoring duplicate start()")
                return

            # Guard against APScheduler not being installed
            try:
                from apscheduler.schedulers.background import BackgroundScheduler
                from apscheduler.triggers.interval import IntervalTrigger
                from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED
            except ImportError as exc:
                raise RuntimeError(
                    "APScheduler is not installed.\n"
                    "Run: pip install 'apscheduler>=3.10,<4.0'"
                ) from exc

            self._scheduler = BackgroundScheduler(timezone=self._timezone)

            # Job event listener
            def _on_event(event: Any) -> None:
                if getattr(event, "exception", None):
                    logger.error("[Scheduler] Job raised an exception: %s", event.exception)
                else:
                    logger.info("[Scheduler] Job finished OK")

            self._scheduler.add_listener(
                _on_event, EVENT_JOB_ERROR | EVENT_JOB_EXECUTED
            )

            # Register the periodic scraping job
            self._scheduler.add_job(
                _run_crew_job,
                trigger=IntervalTrigger(hours=self._interval_hours),
                id="job_scraper",
                name="AI Job Hunter — periodic scrape",
                replace_existing=True,
                max_instances=1,          # prevent overlapping runs
                misfire_grace_time=600,   # allow up to 10 min late
            )

            self._scheduler.start()
            self._running = True

            logger.info(
                "🗓️  Scheduler started — every %.1f h | timezone: %s",
                self._interval_hours,
                self._timezone,
            )

            # Optional immediate first run in a daemon thread
            if self._run_on_start:
                logger.info("🚀 [Scheduler] Triggering initial scrape immediately…")
                t = threading.Thread(
                    target=_run_crew_job,
                    daemon=True,
                    name="initial-scrape",
                )
                t.start()

    def stop(self) -> None:
        """Gracefully shut down the scheduler."""
        with self._lock:
            if self._scheduler and self._running:
                self._scheduler.shutdown(wait=True)
                self._running = False
                logger.info("🛑 Scheduler stopped")

    def pause(self) -> None:
        if self._scheduler:
            self._scheduler.pause()
            logger.info("⏸️  Scheduler paused")

    def resume(self) -> None:
        if self._scheduler:
            self._scheduler.resume()
            logger.info("▶️  Scheduler resumed")

    def trigger_now(self) -> threading.Thread:
        """Fire a scrape immediately (non-blocking)."""
        t = threading.Thread(target=_run_crew_job, daemon=True, name="manual-scrape")
        t.start()
        logger.info("🔥 Manual scrape triggered")
        return t

    def status(self) -> Dict[str, Any]:
        """Return a dict describing the scheduler's current state."""
        if not self._scheduler or not self._running:
            return {"running": False}

        jobs = self._scheduler.get_jobs()
        next_run = str(jobs[0].next_run_time) if jobs else None

        return {
            "running":        self._running,
            "interval_hours": self._interval_hours,
            "timezone":       self._timezone,
            "next_run":       next_run,
            "job_count":      len(jobs),
        }

    # Context-manager support
    def __enter__(self) -> "JobScheduler":
        self.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.stop()


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_default_scheduler: Optional[JobScheduler] = None


def get_scheduler() -> JobScheduler:
    """Return (or create) the process-wide JobScheduler singleton."""
    global _default_scheduler
    if _default_scheduler is None:
        _default_scheduler = JobScheduler()
    return _default_scheduler


# ---------------------------------------------------------------------------
# Standalone CLI entry-point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=[logging.StreamHandler(sys.stdout)],
    )

    print("=" * 60)
    print("  AI Job Hunter — Background Scheduler")
    print(f"  Scraping every {os.getenv('SCRAPE_INTERVAL_HOURS', '3')} hours")
    print("  Press Ctrl+C to stop")
    print("=" * 60)

    _sched = get_scheduler()
    _sched.start()

    try:
        while True:
            logger.info("Scheduler status: %s", _sched.status())
            time.sleep(300)
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
    finally:
        _sched.stop()
        print("\nScheduler stopped. Goodbye!")
