"""
crew.py — CrewAI architecture for the AI Job Hunter system.

FIXES APPLIED
=============
1. sys.path.insert() so this file is importable when run from project root
   or via `python src/…/main.py` without `pip install -e .`.
2. All intra-package imports converted to relative imports (from .tools.x import Y)
   so the package works regardless of how PYTHONPATH is set.
3. agents_config / tasks_config are YAML file paths (strings) — @CrewBase
   resolves them into dicts automatically. Agent and Task methods must
   NOT subscript those attributes with [key]; instead pass the key string
   directly to Agent(config=…) / Task(config=…) — the @agent / @task
   decorators in modern crewai receive the dict entry automatically via
   the method name lookup. We use the correct pattern:
       Agent(config=self.agents_config["key"], ...)
   which works because @CrewBase loads the yaml and makes agents_config
   a dict by the time __init__ runs.
4. DEFAULT_LLM moved inside the class to ensure env vars are loaded first.
5. verbose=True kept; memory=False added to avoid embedding-provider errors
   when no embedding config is present.
"""
from __future__ import annotations

import sys
import os
from pathlib import Path

# ── Ensure src/ is on sys.path (safe to add multiple times) ───────────────
_SRC_DIR = Path(__file__).resolve().parents[2]
if str(_SRC_DIR) not in sys.path:
    sys.path.insert(0, str(_SRC_DIR))

from dotenv import load_dotenv
load_dotenv()

from crewai import Agent, Crew, Process, Task, LLM
from crewai.project import CrewBase, agent, crew, task

# ── Tool imports — relative so they resolve inside the package ────────────
from .tools.job_scraper_google_jobs import GoogleJobsScraperTool
from .tools.linkedin_jobs_scraper import LinkedInJobsScraper
from .tools.indeed_jobs_scraper import IndeedJobsScraper
from .tools.wellfound_scraper import WellfoundScraper
from .tools.naukri_scraper import NaukriScraper
from .tools.startup_job_boards_scraper import StartupJobBoardsScraper
from .tools.multi_source_job_aggregator import MultiSourceJobAggregator
from .tools.job_database_manager import JobDatabaseManager
from .tools.job_matcher import JobMatcherTool
from .tools.job_deduplication_tool import JobDeduplicationTool
from .tools.resume_generator import AIResumeGeneratorTool
from .tools.resume_template_system import ResumeTemplateSystem
from .tools.application_tracker import ApplicationTrackerTool
from .tools.job_analytics_tool import JobSearchAnalyticsTool


@CrewBase
class JobHunterCrew:
    """
    Fully autonomous AI Job Hunter.

    Discovers jobs from 6 sources, deduplicates, scores, generates resumes,
    tracks applications, and produces analytics — all sequentially.
    """

    # @CrewBase resolves these relative to the file that defines the class.
    agents_config = "config/agents.yaml"
    tasks_config  = "config/tasks.yaml"

    # ------------------------------------------------------------------
    # LLM — built lazily so OPENAI_API_KEY is definitely loaded first
    # ------------------------------------------------------------------

    def _llm(self) -> LLM:
        return LLM(
            model=os.getenv("OPENAI_MODEL_NAME", "gpt-4o-mini"),
            temperature=float(os.getenv("LLM_TEMPERATURE", "0.7")),
        )

    # ==================================================================
    # AGENTS
    # ==================================================================

    @agent
    def multi_source_job_search_specialist(self) -> Agent:
        return Agent(
            config=self.agents_config["multi_source_job_search_specialist"],
            tools=[
                GoogleJobsScraperTool(),
                LinkedInJobsScraper(),
                IndeedJobsScraper(),
                WellfoundScraper(),
                NaukriScraper(),
                StartupJobBoardsScraper(),
                MultiSourceJobAggregator(),
                JobDatabaseManager(),
            ],
            allow_delegation=False,
            max_iter=30,
            llm=self._llm(),
        )

    @agent
    def job_data_analyst(self) -> Agent:
        return Agent(
            config=self.agents_config["job_data_analyst"],
            tools=[JobDatabaseManager()],
            allow_delegation=False,
            max_iter=25,
            llm=self._llm(),
        )

    @agent
    def job_description_analyzer(self) -> Agent:
        return Agent(
            config=self.agents_config["job_description_analyzer"],
            tools=[JobDatabaseManager()],
            allow_delegation=False,
            max_iter=25,
            llm=self._llm(),
        )

    @agent
    def data_cleaning_deduplication_specialist(self) -> Agent:
        return Agent(
            config=self.agents_config["data_cleaning_deduplication_specialist"],
            tools=[JobDeduplicationTool(), MultiSourceJobAggregator(), JobDatabaseManager()],
            allow_delegation=False,
            max_iter=25,
            llm=self._llm(),
        )

    @agent
    def visa_sponsorship_analyzer(self) -> Agent:
        return Agent(
            config=self.agents_config["visa_sponsorship_analyzer"],
            tools=[],
            allow_delegation=False,
            max_iter=25,
            llm=self._llm(),
        )

    @agent
    def enhanced_job_match_evaluator(self) -> Agent:
        return Agent(
            config=self.agents_config["enhanced_job_match_evaluator"],
            tools=[JobMatcherTool(), JobDatabaseManager()],
            allow_delegation=False,
            max_iter=25,
            llm=self._llm(),
        )

    @agent
    def job_quality_filter(self) -> Agent:
        return Agent(
            config=self.agents_config["job_quality_filter"],
            tools=[JobDatabaseManager()],
            allow_delegation=False,
            max_iter=25,
            llm=self._llm(),
        )

    @agent
    def ats_resume_generator(self) -> Agent:
        return Agent(
            config=self.agents_config["ats_resume_generator"],
            tools=[AIResumeGeneratorTool(), ResumeTemplateSystem(), JobDatabaseManager()],
            allow_delegation=False,
            max_iter=30,
            llm=self._llm(),
        )

    @agent
    def application_tracker_specialist(self) -> Agent:
        return Agent(
            config=self.agents_config["application_tracker_specialist"],
            tools=[ApplicationTrackerTool(), JobDatabaseManager()],
            allow_delegation=False,
            max_iter=25,
            llm=self._llm(),
        )

    @agent
    def job_search_analytics_specialist(self) -> Agent:
        return Agent(
            config=self.agents_config["job_search_analytics_specialist"],
            tools=[JobSearchAnalyticsTool(), JobDatabaseManager()],
            allow_delegation=False,
            max_iter=25,
            llm=self._llm(),
        )

    # ==================================================================
    # TASKS
    # ==================================================================

    @task
    def large_scale_job_discovery(self) -> Task:
        return Task(config=self.tasks_config["large_scale_job_discovery"])

    @task
    def job_deduplication_quality_control(self) -> Task:
        return Task(config=self.tasks_config["job_deduplication_quality_control"])

    @task
    def detailed_job_description_analysis(self) -> Task:
        return Task(config=self.tasks_config["detailed_job_description_analysis"])

    @task
    def analyze_visa_sponsorship_likelihood(self) -> Task:
        return Task(config=self.tasks_config["analyze_visa_sponsorship_likelihood"])

    @task
    def enhanced_match_scoring_priority_assignment(self) -> Task:
        return Task(config=self.tasks_config["enhanced_match_scoring_priority_assignment"])

    @task
    def filter_jobs_by_match_score_threshold(self) -> Task:
        return Task(config=self.tasks_config["filter_jobs_by_match_score_threshold"])

    @task
    def resume_template_optimization_generation(self) -> Task:
        return Task(config=self.tasks_config["resume_template_optimization_generation"])

    @task
    def application_tracking_lifecycle_management(self) -> Task:
        return Task(config=self.tasks_config["application_tracking_lifecycle_management"])

    @task
    def job_analytics_performance_insights(self) -> Task:
        return Task(config=self.tasks_config["job_analytics_performance_insights"])

    @task
    def final_job_applications_report_with_tailored_resumes(self) -> Task:
        return Task(
            config=self.tasks_config["final_job_applications_report_with_tailored_resumes"]
        )

    # ==================================================================
    # CREW
    # ==================================================================

    @crew
    def crew(self) -> Crew:
        """Creates the fully autonomous AI Job Hunter crew."""
        return Crew(
            agents=self.agents,   # populated by @CrewBase from @agent methods
            tasks=self.tasks,     # populated by @CrewBase from @task methods
            process=Process.sequential,
            verbose=True,
            memory=False,         # disable to avoid requiring an embedding provider
        )
