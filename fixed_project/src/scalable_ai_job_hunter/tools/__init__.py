"""
AI Job Hunter — Tools package.

FIXES APPLIED
=============
All imports converted to relative (from .module import Class) so the package
resolves correctly whether it is installed via `pip install -e .` or run
directly with sys.path pointing at the src/ directory.

Eager imports here also validate that every tool module is importable at
package load time — any broken dependency surfaces immediately with a clear
error rather than at runtime inside a crew task.
"""
from .job_scraper_google_jobs   import GoogleJobsScraperTool
from .linkedin_jobs_scraper     import LinkedInJobsScraper
from .indeed_jobs_scraper       import IndeedJobsScraper
from .wellfound_scraper         import WellfoundScraper
from .naukri_scraper            import NaukriScraper
from .startup_job_boards_scraper import StartupJobBoardsScraper
from .multi_source_job_aggregator import MultiSourceJobAggregator
from .job_database_manager      import JobDatabaseManager
from .job_matcher               import JobMatcherTool
from .resume_generator          import AIResumeGeneratorTool
from .resume_template_system    import ResumeTemplateSystem
from .application_tracker       import ApplicationTrackerTool, GoogleSheetsTracker
from .job_analytics_tool        import JobSearchAnalyticsTool
from .job_deduplication_tool    import JobDeduplicationTool

__all__ = [
    "GoogleJobsScraperTool",
    "LinkedInJobsScraper",
    "IndeedJobsScraper",
    "WellfoundScraper",
    "NaukriScraper",
    "StartupJobBoardsScraper",
    "MultiSourceJobAggregator",
    "JobDatabaseManager",
    "JobMatcherTool",
    "AIResumeGeneratorTool",
    "ResumeTemplateSystem",
    "ApplicationTrackerTool",
    "GoogleSheetsTracker",
    "JobSearchAnalyticsTool",
    "JobDeduplicationTool",
]
