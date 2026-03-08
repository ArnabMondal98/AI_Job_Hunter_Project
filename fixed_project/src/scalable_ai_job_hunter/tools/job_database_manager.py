"""
Job Database Manager — SQLite-backed persistent job storage.
FIXED: DB path now uses PROJECT_ROOT/data/jobs.db correctly.
Stores scraped jobs, match scores, and application status locally.
"""
import os
import json
import sqlite3
import logging
from datetime import datetime
from pathlib import Path
from typing import Type, List, Dict, Any, Optional

from pydantic import BaseModel, Field
from crewai.tools import BaseTool

logger = logging.getLogger(__name__)

# Resolve DB path: look for data/ folder relative to this file's project root
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
DB_PATH = str(_PROJECT_ROOT / "data" / "jobs.db")


def get_connection(db_path: str = DB_PATH) -> sqlite3.Connection:
    """Return a SQLite connection with row factory."""
    os.makedirs(os.path.dirname(db_path), exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def initialize_db(db_path: str = DB_PATH) -> None:
    """Create tables if they don't exist."""
    with get_connection(db_path) as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS jobs (
                id              TEXT PRIMARY KEY,
                title           TEXT NOT NULL,
                company         TEXT,
                location        TEXT,
                url             TEXT,
                source          TEXT,
                description     TEXT,
                salary          TEXT,
                skills          TEXT,
                remote_option   TEXT,
                visa_sponsorship TEXT,
                match_score     REAL DEFAULT 0,
                application_status TEXT DEFAULT 'NOT_APPLIED',
                resume_file     TEXT,
                scraped_at      TEXT,
                created_at      TEXT DEFAULT (datetime('now')),
                updated_at      TEXT DEFAULT (datetime('now'))
            );

            CREATE TABLE IF NOT EXISTS application_history (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id          TEXT NOT NULL,
                old_status      TEXT,
                new_status      TEXT,
                notes           TEXT,
                changed_at      TEXT DEFAULT (datetime('now')),
                FOREIGN KEY(job_id) REFERENCES jobs(id)
            );

            CREATE INDEX IF NOT EXISTS idx_jobs_source ON jobs(source);
            CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(application_status);
            CREATE INDEX IF NOT EXISTS idx_jobs_score ON jobs(match_score);
        """)
        conn.commit()


# Ensure DB is initialized on module load
try:
    initialize_db()
except Exception as _e:
    logger.warning("Could not initialize job DB: %s", _e)


# ---------------------------------------------------------------------------
# Input schema
# ---------------------------------------------------------------------------

class DBManagerInput(BaseModel):
    action: str = Field(
        ...,
        description=(
            "Action to perform: insert_jobs, get_jobs, update_status, "
            "search_jobs, get_stats, delete_job, upsert_job"
        )
    )
    jobs_json: Optional[str] = Field(
        default=None,
        description="JSON array of job objects to insert/upsert"
    )
    job_id: Optional[str] = Field(
        default=None,
        description="Job ID for update/delete operations"
    )
    new_status: Optional[str] = Field(
        default=None,
        description="New application status: NOT_APPLIED, APPLIED, INTERVIEW, REJECTED, OFFER"
    )
    resume_file: Optional[str] = Field(
        default=None,
        description="Path to the generated resume file for this job"
    )
    search_query: Optional[str] = Field(
        default=None,
        description="Search term for searching jobs by title/company/location"
    )
    status_filter: Optional[str] = Field(
        default=None,
        description="Filter jobs by application_status"
    )
    source_filter: Optional[str] = Field(
        default=None,
        description="Filter jobs by source platform"
    )
    min_score: Optional[float] = Field(
        default=None,
        description="Filter jobs with match_score >= this value"
    )
    limit: int = Field(default=50, description="Max number of jobs to return")
    notes: Optional[str] = Field(default=None, description="Notes for status update")


# ---------------------------------------------------------------------------
# Tool
# ---------------------------------------------------------------------------

class JobDatabaseManager(BaseTool):
    """SQLite-backed persistent storage for scraped jobs, scores, and application status."""

    name: str = "job_database_manager"
    description: str = (
        "Manages a local SQLite job database. "
        "Supports: insert_jobs (bulk insert scraped jobs), get_jobs (query with filters), "
        "update_status (track application progress), search_jobs (text search), "
        "get_stats (aggregated analytics), delete_job, upsert_job. "
        "Database stored at data/jobs.db in project root."
    )
    args_schema: Type[BaseModel] = DBManagerInput
    db_path: str = DB_PATH

    def _run(
        self,
        action: str,
        jobs_json: Optional[str] = None,
        job_id: Optional[str] = None,
        new_status: Optional[str] = None,
        resume_file: Optional[str] = None,
        search_query: Optional[str] = None,
        status_filter: Optional[str] = None,
        source_filter: Optional[str] = None,
        min_score: Optional[float] = None,
        limit: int = 50,
        notes: Optional[str] = None,
    ) -> str:
        try:
            initialize_db(self.db_path)

            dispatch = {
                "insert_jobs": lambda: self._insert_jobs(jobs_json),
                "upsert_job": lambda: self._upsert_job(jobs_json),
                "get_jobs": lambda: self._get_jobs(status_filter, source_filter, min_score, limit),
                "update_status": lambda: self._update_status(job_id, new_status, resume_file, notes),
                "search_jobs": lambda: self._search_jobs(search_query, limit),
                "get_stats": lambda: self._get_stats(),
                "delete_job": lambda: self._delete_job(job_id),
            }

            if action not in dispatch:
                return json.dumps({
                    "success": False,
                    "error": f"Unknown action: {action}",
                    "available_actions": list(dispatch.keys()),
                })

            return dispatch[action]()

        except Exception as e:
            logger.error("JobDatabaseManager error in action '%s': %s", action, e)
            return json.dumps({"success": False, "error": str(e)})

    def _insert_jobs(self, jobs_json: Optional[str]) -> str:
        if not jobs_json:
            return json.dumps({"success": False, "error": "jobs_json is required"})

        try:
            jobs = json.loads(jobs_json)
            if not isinstance(jobs, list):
                jobs = [jobs]
        except json.JSONDecodeError as e:
            return json.dumps({"success": False, "error": f"Invalid JSON: {e}"})

        inserted = skipped = 0
        now = datetime.now().isoformat()

        with get_connection(self.db_path) as conn:
            for job in jobs:
                try:
                    skills = job.get("skills", [])
                    if isinstance(skills, list):
                        skills = json.dumps(skills)

                    conn.execute(
                        """
                        INSERT OR IGNORE INTO jobs
                            (id, title, company, location, url, source, description,
                             salary, skills, remote_option, visa_sponsorship,
                             match_score, scraped_at, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            job.get("id") or self._make_id(job),
                            job.get("title", ""),
                            job.get("company", ""),
                            job.get("location", ""),
                            job.get("url", ""),
                            job.get("source", ""),
                            job.get("description", ""),
                            job.get("salary", ""),
                            skills,
                            job.get("remote_option", ""),
                            job.get("visa_sponsorship", ""),
                            job.get("match_score", 0),
                            job.get("scraped_at", now),
                            now,
                            now,
                        ),
                    )
                    inserted += 1
                except sqlite3.IntegrityError:
                    skipped += 1
                except Exception as e:
                    logger.debug("Job insert error: %s", e)
                    skipped += 1

            conn.commit()

        return json.dumps({
            "success": True,
            "inserted": inserted,
            "skipped_duplicates": skipped,
            "total_processed": len(jobs),
        })

    def _upsert_job(self, jobs_json: Optional[str]) -> str:
        if not jobs_json:
            return json.dumps({"success": False, "error": "jobs_json is required"})

        try:
            job = json.loads(jobs_json)
            if isinstance(job, list):
                job = job[0]
        except json.JSONDecodeError as e:
            return json.dumps({"success": False, "error": f"Invalid JSON: {e}"})

        now = datetime.now().isoformat()
        skills = job.get("skills", [])
        if isinstance(skills, list):
            skills = json.dumps(skills)

        with get_connection(self.db_path) as conn:
            conn.execute(
                """
                INSERT INTO jobs (id, title, company, location, url, source, description,
                    salary, skills, remote_option, visa_sponsorship, match_score,
                    application_status, resume_file, scraped_at, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    match_score = excluded.match_score,
                    application_status = COALESCE(excluded.application_status, jobs.application_status),
                    resume_file = COALESCE(excluded.resume_file, jobs.resume_file),
                    updated_at = excluded.updated_at
                """,
                (
                    job.get("id") or self._make_id(job),
                    job.get("title", ""),
                    job.get("company", ""),
                    job.get("location", ""),
                    job.get("url", ""),
                    job.get("source", ""),
                    job.get("description", ""),
                    job.get("salary", ""),
                    skills,
                    job.get("remote_option", ""),
                    job.get("visa_sponsorship", ""),
                    job.get("match_score", 0),
                    job.get("application_status", "NOT_APPLIED"),
                    job.get("resume_file", ""),
                    job.get("scraped_at", now),
                    now,
                    now,
                ),
            )
            conn.commit()

        return json.dumps({"success": True, "job_id": job.get("id"), "action": "upserted"})

    def _get_jobs(
        self,
        status_filter: Optional[str],
        source_filter: Optional[str],
        min_score: Optional[float],
        limit: int,
    ) -> str:
        conditions: List[str] = []
        params: List[Any] = []

        if status_filter:
            conditions.append("application_status = ?")
            params.append(status_filter)
        if source_filter:
            conditions.append("source = ?")
            params.append(source_filter)
        if min_score is not None:
            conditions.append("match_score >= ?")
            params.append(min_score)

        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        params.append(limit)

        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                f"SELECT * FROM jobs {where} ORDER BY match_score DESC, created_at DESC LIMIT ?",
                params,
            ).fetchall()

        jobs = [self._row_to_dict(r) for r in rows]
        return json.dumps({"success": True, "total": len(jobs), "jobs": jobs})

    def _update_status(
        self,
        job_id: Optional[str],
        new_status: Optional[str],
        resume_file: Optional[str],
        notes: Optional[str],
    ) -> str:
        if not job_id or not new_status:
            return json.dumps({"success": False, "error": "job_id and new_status are required"})

        valid_statuses = ["NOT_APPLIED", "APPLIED", "INTERVIEW", "REJECTED", "OFFER"]
        if new_status not in valid_statuses:
            return json.dumps({
                "success": False,
                "error": f"Invalid status. Must be one of: {valid_statuses}"
            })

        now = datetime.now().isoformat()

        with get_connection(self.db_path) as conn:
            row = conn.execute(
                "SELECT application_status FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if not row:
                return json.dumps({"success": False, "error": f"Job ID {job_id} not found"})

            old_status = row["application_status"]

            conn.execute(
                """
                UPDATE jobs
                SET application_status = ?,
                    resume_file = COALESCE(?, resume_file),
                    updated_at = ?
                WHERE id = ?
                """,
                (new_status, resume_file, now, job_id),
            )

            conn.execute(
                """
                INSERT INTO application_history (job_id, old_status, new_status, notes, changed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (job_id, old_status, new_status, notes, now),
            )
            conn.commit()

        return json.dumps({
            "success": True,
            "job_id": job_id,
            "old_status": old_status,
            "new_status": new_status,
        })

    def _search_jobs(self, search_query: Optional[str], limit: int) -> str:
        if not search_query:
            return json.dumps({"success": False, "error": "search_query is required"})

        term = f"%{search_query}%"
        with get_connection(self.db_path) as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE title LIKE ? OR company LIKE ? OR location LIKE ? OR description LIKE ?
                ORDER BY match_score DESC LIMIT ?
                """,
                (term, term, term, term, limit),
            ).fetchall()

        jobs = [self._row_to_dict(r) for r in rows]
        return json.dumps({"success": True, "query": search_query, "total": len(jobs), "jobs": jobs})

    def _get_stats(self) -> str:
        with get_connection(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) as c FROM jobs").fetchone()["c"]

            status_rows = conn.execute(
                "SELECT application_status, COUNT(*) as c FROM jobs GROUP BY application_status"
            ).fetchall()

            source_rows = conn.execute(
                "SELECT source, COUNT(*) as c FROM jobs GROUP BY source"
            ).fetchall()

            score_rows = conn.execute(
                """
                SELECT
                    AVG(match_score) as avg_score,
                    MAX(match_score) as max_score,
                    COUNT(CASE WHEN match_score >= 75 THEN 1 END) as high_match
                FROM jobs
                """
            ).fetchone()

        return json.dumps({
            "success": True,
            "stats": {
                "total_jobs": total,
                "by_status": {r["application_status"]: r["c"] for r in status_rows},
                "by_source": {r["source"]: r["c"] for r in source_rows},
                "score_stats": {
                    "average": round(score_rows["avg_score"] or 0, 1),
                    "max": score_rows["max_score"] or 0,
                    "high_match_count": score_rows["high_match"] or 0,
                },
            }
        })

    def _delete_job(self, job_id: Optional[str]) -> str:
        if not job_id:
            return json.dumps({"success": False, "error": "job_id is required"})

        with get_connection(self.db_path) as conn:
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.commit()

        return json.dumps({"success": True, "deleted_job_id": job_id})

    def _make_id(self, job: Dict[str, Any]) -> str:
        import hashlib
        raw = f"{job.get('title', '')}|{job.get('company', '')}|{job.get('url', '')}"
        return hashlib.md5(raw.encode()).hexdigest()[:12]

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        try:
            d["skills"] = json.loads(d.get("skills") or "[]")
        except (json.JSONDecodeError, TypeError):
            d["skills"] = []
        return d
