"""
application_tracker.py — Job application lifecycle tracking tool.
FIXED: Replaced mutable class-level list (shared across instances) with
       a proper instance field using model_post_init.
"""
import os
import json
import uuid
from datetime import datetime
from typing import Type, Dict, Any, List, Optional

from crewai.tools import BaseTool
from pydantic import BaseModel, Field


class ApplicationTrackerInput(BaseModel):
    """Input schema for Application Tracker Tool."""
    action: str = Field(
        ...,
        description=(
            "Action: add_application, update_status, get_by_status, "
            "get_followups, summary, export, search, metrics"
        )
    )
    application_data: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Application data dict (required for add_application)"
    )
    job_link: Optional[str] = Field(
        default=None,
        description="Job link for update_status"
    )
    new_status: Optional[str] = Field(
        default=None,
        description="New status: NOT_APPLIED, APPLIED, INTERVIEW, REJECTED, OFFER"
    )
    notes: Optional[str] = Field(default=None, description="Notes for status update")
    status_filter: Optional[str] = Field(default=None, description="Status to filter by")
    search_term: Optional[str] = Field(default=None, description="Search term")


class ApplicationTrackerTool(BaseTool):
    """Tracks job applications — add, update status, search, and report."""

    name: str = "application_tracker"
    description: str = (
        "Tracks job applications with comprehensive data management. "
        "Actions: add_application, update_status, get_by_status, "
        "get_followups, summary, export, search, metrics"
    )
    args_schema: Type[BaseModel] = ApplicationTrackerInput

    # FIXED: use Optional[List] with default_factory via model_config
    # Pydantic V2 requires class-level field declarations
    _applications: List[Dict[str, Any]] = []
    _valid_statuses: List[str] = ["NOT_APPLIED", "APPLIED", "INTERVIEW", "REJECTED", "OFFER"]

    def model_post_init(self, __context: Any) -> None:
        """Initialize instance-level applications list."""
        object.__setattr__(self, '_applications', [])

    def _run(
        self,
        action: str,
        application_data: Optional[Dict[str, Any]] = None,
        job_link: Optional[str] = None,
        new_status: Optional[str] = None,
        notes: Optional[str] = None,
        status_filter: Optional[str] = None,
        search_term: Optional[str] = None,
    ) -> str:
        try:
            dispatch = {
                "add_application": lambda: self._add_application(application_data),
                "update_status": lambda: self._update_status(job_link, new_status, notes or ""),
                "get_by_status": lambda: self._get_by_status(status_filter),
                "get_followups": lambda: self._get_followups(),
                "summary": lambda: self._summary(),
                "export": lambda: self._export(),
                "search": lambda: self._search(search_term),
                "metrics": lambda: self._metrics(),
            }

            if action not in dispatch:
                return json.dumps({
                    "success": False,
                    "error": f"Unknown action: {action}",
                    "available_actions": list(dispatch.keys()),
                })

            return dispatch[action]()

        except Exception as e:
            return json.dumps({"success": False, "error": f"Unexpected error: {str(e)}"})

    @property
    def _apps(self) -> List[Dict[str, Any]]:
        try:
            return object.__getattribute__(self, '_applications')
        except AttributeError:
            object.__setattr__(self, '_applications', [])
            return object.__getattribute__(self, '_applications')

    def _find_by_link(self, job_link: str) -> Optional[Dict[str, Any]]:
        return next((a for a in self._apps if a.get("job_link") == job_link), None)

    def _add_application(self, data: Optional[Dict[str, Any]]) -> str:
        if not data:
            return json.dumps({"success": False, "error": "application_data is required"})

        required = ["company", "job_title", "job_link"]
        missing = [f for f in required if not data.get(f)]
        if missing:
            return json.dumps({"success": False, "error": f"Missing fields: {missing}"})

        if self._find_by_link(data["job_link"]):
            return json.dumps({"success": False, "error": "Application with this job_link already exists"})

        app = {
            "id": str(uuid.uuid4()),
            "company": data["company"],
            "job_title": data["job_title"],
            "job_link": data["job_link"],
            "application_date": data.get("application_date", datetime.now().strftime("%Y-%m-%d")),
            "resume_version": data.get("resume_version", "v1.0"),
            "application_status": data.get("application_status", "NOT_APPLIED"),
            "match_score": data.get("match_score", 0),
            "follow_up_date": data.get("follow_up_date"),
            "notes": data.get("notes", ""),
            "visa_sponsorship_available": data.get("visa_sponsorship_available", False),
            "location": data.get("location", ""),
            "salary_range": data.get("salary_range", ""),
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
        }
        self._apps.append(app)
        return json.dumps({
            "success": True,
            "message": "Application added",
            "application_id": app["id"],
            "total_applications": len(self._apps),
        })

    def _update_status(self, job_link: Optional[str], new_status: Optional[str], notes: str = "") -> str:
        if not job_link or not new_status:
            return json.dumps({"success": False, "error": "job_link and new_status are required"})
        if new_status not in self._valid_statuses:
            return json.dumps({"success": False, "error": f"Invalid status. Use: {self._valid_statuses}"})

        app = self._find_by_link(job_link)
        if not app:
            return json.dumps({"success": False, "error": "Application not found"})

        old = app["application_status"]
        app["application_status"] = new_status
        app["updated_at"] = datetime.now().isoformat()
        if notes:
            app["notes"] = f"{app['notes']}\n{datetime.now().strftime('%Y-%m-%d')}: {notes}".strip()

        return json.dumps({"success": True, "old_status": old, "new_status": new_status})

    def _get_by_status(self, status: Optional[str]) -> str:
        if not status or status not in self._valid_statuses:
            return json.dumps({"success": False, "error": f"Valid statuses: {self._valid_statuses}"})
        filtered = [a for a in self._apps if a["application_status"] == status]
        return json.dumps({"success": True, "status": status, "count": len(filtered), "applications": filtered})

    def _get_followups(self) -> str:
        today = datetime.now().date()
        results = []
        for app in self._apps:
            fu = app.get("follow_up_date")
            if fu:
                try:
                    fu_date = datetime.strptime(fu, "%Y-%m-%d").date()
                    if fu_date <= today:
                        c = app.copy()
                        c["days_overdue"] = (today - fu_date).days
                        results.append(c)
                except ValueError:
                    pass
        results.sort(key=lambda x: x["days_overdue"], reverse=True)
        return json.dumps({"success": True, "count": len(results), "followups_needed": results})

    def _summary(self) -> str:
        total = len(self._apps)
        if not total:
            return json.dumps({"success": True, "message": "No applications yet"})

        status_counts = {s: sum(1 for a in self._apps if a["application_status"] == s) for s in self._valid_statuses}
        scores = [a["match_score"] for a in self._apps if a.get("match_score") is not None]
        avg_score = sum(scores) / len(scores) if scores else 0

        return json.dumps({
            "success": True,
            "summary": {
                "total_applications": total,
                "status_breakdown": status_counts,
                "average_match_score": round(avg_score, 2),
            }
        })

    def _export(self) -> str:
        return json.dumps({
            "success": True,
            "export_timestamp": datetime.now().isoformat(),
            "total_applications": len(self._apps),
            "applications": self._apps,
        })

    def _search(self, term: Optional[str]) -> str:
        if not term:
            return json.dumps({"success": False, "error": "search_term is required"})
        tl = term.lower()
        matches = [a for a in self._apps if tl in a["company"].lower() or tl in a["job_title"].lower()]
        return json.dumps({"success": True, "search_term": term, "matches_found": len(matches), "applications": matches})

    def _metrics(self) -> str:
        if not self._apps:
            return json.dumps({"success": True, "message": "No applications to analyze"})
        return json.dumps({"success": True, "metrics": {"total_applications": len(self._apps)}})


# ---------------------------------------------------------------------------
# Google Sheets Extension
# ---------------------------------------------------------------------------

class GoogleSheetsTrackerInput(BaseModel):
    """Input schema for Google Sheets Application Tracker."""
    action: str = Field(..., description="Action: sync_to_sheets, append_row, read_sheet, update_row")
    job_data: Optional[Dict[str, Any]] = Field(default=None)
    row_index: Optional[int] = Field(default=None)
    jobs_list: Optional[List[Dict[str, Any]]] = Field(default=None)


class GoogleSheetsTracker(BaseTool):
    """
    Syncs job application data to Google Sheets.
    Requires GOOGLE_SHEET_ID and GOOGLE_SERVICE_ACCOUNT_JSON env vars.
    """

    name: str = "google_sheets_tracker"
    description: str = (
        "Syncs job application data to Google Sheets. "
        "Actions: sync_to_sheets, append_row, read_sheet, update_row. "
        "Requires GOOGLE_SHEET_ID and GOOGLE_SERVICE_ACCOUNT_JSON env vars."
    )
    args_schema: Type[BaseModel] = GoogleSheetsTrackerInput

    SHEET_HEADERS: List[str] = [
        "job_title", "company", "location", "source", "match_score",
        "application_status", "resume_file", "job_url", "notes", "date_added"
    ]

    def _run(
        self,
        action: str,
        job_data: Optional[Dict[str, Any]] = None,
        row_index: Optional[int] = None,
        jobs_list: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        try:
            service = self._get_sheets_service()
            if not service:
                return json.dumps({
                    "success": False,
                    "error": "Google Sheets not configured. Set GOOGLE_SHEET_ID and GOOGLE_SERVICE_ACCOUNT_JSON.",
                })

            sheet_id = os.getenv("GOOGLE_SHEET_ID", "")
            if not sheet_id:
                return json.dumps({"success": False, "error": "GOOGLE_SHEET_ID not set"})

            if action == "sync_to_sheets":
                return self._sync_all(service, sheet_id, jobs_list or [])
            elif action == "append_row":
                return self._append_row(service, sheet_id, job_data or {})
            elif action == "read_sheet":
                return self._read_sheet(service, sheet_id)
            elif action == "update_row":
                return self._update_row(service, sheet_id, row_index, job_data or {})
            else:
                return json.dumps({"success": False, "error": f"Unknown action: {action}"})

        except Exception as e:
            return json.dumps({"success": False, "error": str(e)})

    def _get_sheets_service(self):
        try:
            from google.oauth2 import service_account
            from googleapiclient.discovery import build

            creds_path = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "")
            if not creds_path or not os.path.exists(creds_path):
                return None

            creds = service_account.Credentials.from_service_account_file(
                creds_path,
                scopes=["https://www.googleapis.com/auth/spreadsheets"],
            )
            return build("sheets", "v4", credentials=creds)
        except (ImportError, Exception):
            return None

    def _ensure_header(self, service, sheet_id: str) -> None:
        result = service.spreadsheets().values().get(
            spreadsheetId=sheet_id, range="A1:J1"
        ).execute()
        if not result.get("values"):
            service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range="A1",
                valueInputOption="RAW",
                body={"values": [self.SHEET_HEADERS]},
            ).execute()

    def _job_to_row(self, job: Dict[str, Any]) -> List[str]:
        return [
            str(job.get("title", job.get("job_title", ""))),
            str(job.get("company", "")),
            str(job.get("location", "")),
            str(job.get("source", "")),
            str(job.get("match_score", "")),
            str(job.get("application_status", "NOT_APPLIED")),
            str(job.get("resume_file", "")),
            str(job.get("url", job.get("job_url", ""))),
            str(job.get("notes", "")),
            datetime.now().strftime("%Y-%m-%d"),
        ]

    def _sync_all(self, service, sheet_id: str, jobs: List[Dict[str, Any]]) -> str:
        self._ensure_header(service, sheet_id)
        rows = [self._job_to_row(j) for j in jobs]
        if rows:
            service.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range="A2",
                valueInputOption="RAW",
                insertDataOption="INSERT_ROWS",
                body={"values": rows},
            ).execute()
        return json.dumps({"success": True, "rows_written": len(rows)})

    def _append_row(self, service, sheet_id: str, job: Dict[str, Any]) -> str:
        self._ensure_header(service, sheet_id)
        row = self._job_to_row(job)
        service.spreadsheets().values().append(
            spreadsheetId=sheet_id,
            range="A2",
            valueInputOption="RAW",
            insertDataOption="INSERT_ROWS",
            body={"values": [row]},
        ).execute()
        return json.dumps({"success": True, "row_written": row})

    def _read_sheet(self, service, sheet_id: str) -> str:
        result = service.spreadsheets().values().get(
            spreadsheetId=sheet_id, range="A1:J1000"
        ).execute()
        values = result.get("values", [])
        if not values:
            return json.dumps({"success": True, "rows": []})
        headers = values[0]
        rows = [dict(zip(headers, row)) for row in values[1:]]
        return json.dumps({"success": True, "total": len(rows), "rows": rows})

    def _update_row(self, service, sheet_id: str, row_index: Optional[int], job: Dict[str, Any]) -> str:
        if not row_index:
            return json.dumps({"success": False, "error": "row_index is required"})
        sheet_row = row_index + 1
        row = self._job_to_row(job)
        service.spreadsheets().values().update(
            spreadsheetId=sheet_id,
            range=f"A{sheet_row}:J{sheet_row}",
            valueInputOption="RAW",
            body={"values": [row]},
        ).execute()
        return json.dumps({"success": True, "updated_row": sheet_row})
