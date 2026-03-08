"""
google_drive_resume_upload.py — Upload resume files to Google Drive.

FIXES IN THIS VERSION
=====================
BUG 1  — upload_resume() used PyDrive's LocalWebserverAuth(), which opens
         a browser tab for OAuth confirmation. This blocks a headless /
         server-side run entirely.
         Fixed: replaced with service-account authentication (same
         credentials.json used by google_sheets_logger) via google-auth
         + the Google Drive API v3 directly, no browser required.
         A PyDrive2 fallback is also provided for users who already have
         PyDrive configured.

BUG 2  — drive.CreateFile({"title": file_path}) set the Drive filename to
         the full local path (e.g. "/home/user/output/resumes/foo.txt"),
         not just the base filename.
         Fixed: title is set to Path(file_path).name.

BUG 3  — No error handling: any Drive API error propagated as an unhandled
         exception that crashed process_job().
         Fixed: wrapped in try/except in both the primary and fallback paths;
         caller (main.py) also wraps the call.

BUG 4  — The function printed to stdout rather than logging.
         Fixed: uses Python logging throughout.

BUG 5  — credentials.json was looked up as a relative path, which failed
         when the working directory was not the project root.
         Fixed: resolved relative to the project root via __file__.

Requires (primary path):
    pip install google-api-python-client google-auth

Optional (fallback path):
    pip install PyDrive2
"""
from __future__ import annotations

import logging
import os
from pathlib import Path

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# File lives at: src/scalable_ai_job_hunter/tools/google_drive_resume_upload.py
# Project root:  parents[3]
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_CREDS_PATH   = str(_PROJECT_ROOT / "credentials.json")

_DRIVE_FOLDER_ID = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "")  # optional target folder

_SCOPES = ["https://www.googleapis.com/auth/drive.file"]


# ---------------------------------------------------------------------------
# Primary: google-auth + Drive API v3
# ---------------------------------------------------------------------------

def _upload_with_google_api(file_path: str) -> str:
    """
    Upload using google-api-python-client (service account, headless).
    Returns the Drive file ID.
    """
    from google.oauth2.service_account import Credentials
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    creds   = Credentials.from_service_account_file(_CREDS_PATH, scopes=_SCOPES)
    service = build("drive", "v3", credentials=creds, cache_discovery=False)

    filename = Path(file_path).name
    metadata: dict = {"name": filename}
    if _DRIVE_FOLDER_ID:
        metadata["parents"] = [_DRIVE_FOLDER_ID]

    media = MediaFileUpload(file_path, mimetype="text/plain", resumable=False)

    uploaded = (
        service.files()
        .create(body=metadata, media_body=media, fields="id,name")
        .execute()
    )

    file_id = uploaded.get("id", "")
    logger.info("Uploaded to Google Drive — name: %s | id: %s", filename, file_id)
    return file_id


# ---------------------------------------------------------------------------
# Fallback: PyDrive2 (service-account mode)
# ---------------------------------------------------------------------------

def _upload_with_pydrive(file_path: str) -> str:
    """
    Fallback upload via PyDrive2 using service-account credentials.
    Returns the Drive file ID.
    """
    from pydrive2.auth import GoogleAuth
    from pydrive2.drive import GoogleDrive

    settings = {
        "client_config_backend": "service",
        "service_config": {
            "client_json_file_path": _CREDS_PATH,
        },
    }
    gauth = GoogleAuth(settings=settings)
    gauth.ServiceAuth()
    drive = GoogleDrive(gauth)

    filename = Path(file_path).name          # FIX BUG 2 — use just the basename
    file_meta = {"title": filename}
    if _DRIVE_FOLDER_ID:
        file_meta["parents"] = [{"id": _DRIVE_FOLDER_ID}]

    gfile = drive.CreateFile(file_meta)
    gfile.SetContentFile(file_path)
    gfile.Upload()

    file_id = gfile["id"]
    logger.info("Uploaded to Google Drive (PyDrive2) — name: %s | id: %s", filename, file_id)
    return file_id


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def upload_resume(file_path: str) -> str:
    """
    Upload a resume file to Google Drive.

    FIX BUG 1: uses service-account auth (headless) instead of browser OAuth.
    FIX BUG 2: Drive filename is set to the base filename, not the full path.
    FIX BUG 3: errors are logged and re-raised so the caller can handle them.
    FIX BUG 4: uses logger instead of print().
    FIX BUG 5: credentials.json resolved from project root.

    Parameters
    ----------
    file_path : str
        Absolute path to the resume file to upload.

    Returns
    -------
    str
        Google Drive file ID of the uploaded file.
    """
    if not Path(file_path).exists():
        raise FileNotFoundError(f"Resume file not found: {file_path}")

    if not Path(_CREDS_PATH).exists():
        raise FileNotFoundError(
            f"credentials.json not found at {_CREDS_PATH}. "
            "Place your Google service-account JSON key in the project root."
        )

    # Try primary path (google-api-python-client)
    try:
        return _upload_with_google_api(file_path)
    except ImportError:
        logger.warning(
            "google-api-python-client not installed — trying PyDrive2 fallback"
        )
    except Exception as exc:
        logger.warning("google-api upload failed (%s) — trying PyDrive2 fallback", exc)

    # Fallback path (PyDrive2)
    try:
        return _upload_with_pydrive(file_path)
    except ImportError as exc:
        raise RuntimeError(
            "Neither google-api-python-client nor PyDrive2 is installed.\n"
            "Run: pip install google-api-python-client google-auth"
        ) from exc
    except Exception as exc:
        logger.error("All Google Drive upload methods failed for %s: %s", file_path, exc)
        raise
