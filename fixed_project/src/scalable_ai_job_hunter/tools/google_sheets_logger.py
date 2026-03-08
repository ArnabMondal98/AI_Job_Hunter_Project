"""
google_sheets_logger.py — Log job applications to Google Sheets.

FIXES IN THIS VERSION
=====================
BUG 1  — save_job() accessed job["url"] and job["match_score"] as hard
         dict lookups. When main.py passed "score" instead of "match_score"
         (or "link" instead of "url") this raised KeyError.
         Fixed: all dict accesses now use .get() with safe defaults.

BUG 2  — No error handling around connect_sheet() or append_row().
         A missing credentials.json or network hiccup crashed the whole
         process_job() pipeline.
         Fixed: save_job() wraps the Sheets call in try/except and logs
         the error rather than re-raising, so the rest of the pipeline
         (DB update, etc.) still completes.

BUG 3  — credentials.json path was hardcoded as a relative path, which
         broke when the working directory was not the project root.
         Fixed: resolved relative to the project root via __file__.

BUG 4  — oauth2client is deprecated and not maintained. Replaced with
         google-auth (the current Google-recommended library).
         Falls back to oauth2client if google-auth is not installed so
         existing deployments keep working.

BUG 5  — Sheet column order was undocumented and the "resume" and
         "drive_id" fields passed by main.py were silently dropped.
         Fixed: append_row includes resume path and Drive file ID.

Column layout (1-indexed):
  A  Date
  B  Job Title
  C  Company
  D  Location
  E  Source
  F  URL
  G  Match Score
  H  Resume Path
  I  Drive File ID
  J  Applied (Yes/No)
  K  Status
"""
from __future__ import annotations

import logging
import os
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

SHEET_NAME = os.getenv("GOOGLE_SHEET_NAME", "AI_Job_Hunter_DB")

# Resolve credentials.json relative to the project root
# File lives at: src/scalable_ai_job_hunter/tools/google_sheets_logger.py
# Project root:  parents[3]
_PROJECT_ROOT   = Path(__file__).resolve().parents[3]
_CREDS_PATH     = str(_PROJECT_ROOT / "credentials.json")

_SCOPES = [
    "https://spreadsheets.google.com/feeds",
    "https://www.googleapis.com/auth/drive",
]


# ---------------------------------------------------------------------------
# Authentication helpers
# ---------------------------------------------------------------------------

def _connect_with_google_auth():
    """Authenticate using google-auth (recommended)."""
    import gspread
    from google.oauth2.service_account import Credentials

    creds  = Credentials.from_service_account_file(_CREDS_PATH, scopes=_SCOPES)
    client = gspread.authorize(creds)
    return client


def _connect_with_oauth2client():
    """Fallback: authenticate using legacy oauth2client."""
    import gspread
    from oauth2client.service_account import ServiceAccountCredentials

    creds  = ServiceAccountCredentials.from_json_keyfile_name(_CREDS_PATH, _SCOPES)
    client = gspread.authorize(creds)
    return client


def connect_sheet():
    """
    Return a gspread Worksheet object for SHEET_NAME.

    FIX BUG 3: credentials.json resolved from project root (not cwd).
    FIX BUG 4: tries google-auth first, falls back to oauth2client.
    """
    if not Path(_CREDS_PATH).exists():
        raise FileNotFoundError(
            f"credentials.json not found at {_CREDS_PATH}. "
            "Download your Google service-account key and place it in the project root."
        )

    try:
        client = _connect_with_google_auth()
    except ImportError:
        logger.warning("google-auth not installed — falling back to oauth2client")
        client = _connect_with_oauth2client()

    return client.open(SHEET_NAME).sheet1


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def save_job(job: dict) -> None:
    """
    Append one row to the Google Sheet tracking all applications.

    FIX BUG 1: all dict accesses use .get() so missing / differently-named
               keys never raise KeyError.
    FIX BUG 2: wrapped in try/except so a Sheets failure doesn't kill the
               rest of the pipeline.
    FIX BUG 5: resume path and drive_id are now included in the row.

    Expected keys in `job` (all optional except title/company):
      title, company, location, source, url (or link), match_score (or score),
      resume, drive_id
    """
    # Normalise url/link field (mirrors _job_url() in main.py)
    url = job.get("url") or job.get("link") or ""

    # Normalise score field
    score = job.get("match_score") or job.get("score") or 0

    row = [
        datetime.now().strftime("%Y-%m-%d %H:%M"),   # A — Date
        job.get("title",    ""),                      # B — Job Title
        job.get("company",  ""),                      # C — Company
        job.get("location", ""),                      # D — Location
        job.get("source",   ""),                      # E — Source
        url,                                          # F — URL
        score,                                        # G — Match Score
        job.get("resume",   ""),                      # H — Resume Path
        job.get("drive_id", ""),                      # I — Drive File ID
        "Yes",                                        # J — Applied
        "New",                                        # K — Status
    ]

    try:
        sheet = connect_sheet()
        sheet.append_row(row, value_input_option="USER_ENTERED")
        logger.info(
            "Google Sheets: logged '%s' @ '%s'",
            job.get("title"), job.get("company"),
        )
    except FileNotFoundError as exc:
        logger.error("Google Sheets: %s", exc)
    except Exception as exc:
        logger.error(
            "Google Sheets: failed to log '%s' — %s",
            job.get("title"), exc, exc_info=True,
        )
