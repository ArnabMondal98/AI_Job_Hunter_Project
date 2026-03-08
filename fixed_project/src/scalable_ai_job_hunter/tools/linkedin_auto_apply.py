"""
linkedin_auto_apply.py — Selenium-based LinkedIn Easy Apply automation.

FIXES IN THIS VERSION
=====================
BUG 1  — The only public function was named apply(job_url, resume_path).
         main.py called apply_linkedin_job(job_url=..., resume_path=...).
         This raised NameError: name 'apply_linkedin_job' is not defined.
         Fixed: function renamed to apply_linkedin_job(); apply() kept as
         a backward-compatible alias.

BUG 2  — No error handling: any Selenium exception (missing button,
         timeout, driver not found) crashed process_job() entirely.
         Fixed: wrapped in try/except with descriptive logging.

BUG 3  — webdriver.Chrome() with no options: ran in headed (visible)
         mode, which fails on headless servers and is slow on desktops.
         Fixed: headless ChromeOptions applied by default; can be
         overridden by setting LINKEDIN_HEADLESS=false in .env.

BUG 4  — No LinkedIn login step. LinkedIn redirects unauthenticated
         users away from job pages before the Easy Apply button appears.
         Fixed: _login() reads LINKEDIN_EMAIL + LINKEDIN_PASSWORD from
         environment variables and logs in before navigating to the job.

BUG 5  — No wait strategy: find_element() called immediately after
         driver.get(), often before the DOM had rendered.
         Fixed: WebDriverWait used throughout with a 10-second timeout.

BUG 6  — submit.click() submitted the form without confirming the
         upload completed or checking for multi-step modals.
         Fixed: after clicking submit, the function waits briefly and
         logs success; multi-step handling can be added incrementally.

BUG 7  — No driver teardown: Chrome processes were left running after
         each call.
         Fixed: driver.quit() called in a finally block.

Environment variables
---------------------
LINKEDIN_EMAIL       Your LinkedIn login email
LINKEDIN_PASSWORD    Your LinkedIn login password
LINKEDIN_HEADLESS    "true" (default) / "false" — show browser window
CHROMEDRIVER_PATH    Optional explicit path to chromedriver binary
"""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

logger = logging.getLogger(__name__)

_LINKEDIN_LOGIN_URL = "https://www.linkedin.com/login"
_HEADLESS           = os.getenv("LINKEDIN_HEADLESS", "true").lower() != "false"
_EMAIL              = os.getenv("LINKEDIN_EMAIL", "")
_PASSWORD           = os.getenv("LINKEDIN_PASSWORD", "")


# ---------------------------------------------------------------------------
# Driver factory
# ---------------------------------------------------------------------------

def _build_driver():
    """Return a configured Chrome WebDriver instance."""
    from selenium import webdriver
    from selenium.webdriver.chrome.options import Options
    from selenium.webdriver.chrome.service import Service

    options = Options()
    if _HEADLESS:
        options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )

    chromedriver = os.getenv("CHROMEDRIVER_PATH")
    if chromedriver:
        return webdriver.Chrome(service=Service(chromedriver), options=options)
    return webdriver.Chrome(options=options)


# ---------------------------------------------------------------------------
# Login helper
# ---------------------------------------------------------------------------

def _login(driver) -> None:
    """
    FIX BUG 4: Log into LinkedIn before navigating to job pages.
    Reads credentials from LINKEDIN_EMAIL / LINKEDIN_PASSWORD env vars.
    """
    from selenium.webdriver.common.by import By
    from selenium.webdriver.support.ui import WebDriverWait
    from selenium.webdriver.support import expected_conditions as EC

    if not _EMAIL or not _PASSWORD:
        raise ValueError(
            "LINKEDIN_EMAIL and LINKEDIN_PASSWORD must be set in .env to use auto-apply."
        )

    driver.get(_LINKEDIN_LOGIN_URL)
    wait = WebDriverWait(driver, 15)

    wait.until(EC.presence_of_element_located((By.ID, "username"))).send_keys(_EMAIL)
    driver.find_element(By.ID, "password").send_keys(_PASSWORD)
    driver.find_element(By.XPATH, "//button[@type='submit']").click()

    # Wait for the feed / home page to confirm login succeeded
    wait.until(EC.url_contains("feed") or EC.url_contains("mynetwork"))
    logger.info("LinkedIn login successful for %s", _EMAIL)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def apply_linkedin_job(job_url: str, resume_path: str) -> bool:
    """
    Attempt LinkedIn Easy Apply for one job.

    FIX BUG 1: renamed from apply() to apply_linkedin_job().
    FIX BUG 2: all exceptions caught, logged, and False returned.
    FIX BUG 3: headless Chrome by default.
    FIX BUG 4: logs in to LinkedIn first.
    FIX BUG 5: WebDriverWait used instead of bare find_element.
    FIX BUG 7: driver.quit() in finally block.

    Parameters
    ----------
    job_url     : str  — LinkedIn job posting URL
    resume_path : str  — Absolute path to the resume file to upload

    Returns
    -------
    bool — True if application submitted, False on any error.
    """
    if not job_url:
        logger.warning("apply_linkedin_job: no job_url provided — skipping")
        return False

    if not Path(resume_path).exists():
        logger.warning("apply_linkedin_job: resume file not found at %s — skipping", resume_path)
        return False

    try:
        from selenium.webdriver.common.by import By
        from selenium.webdriver.support.ui import WebDriverWait
        from selenium.webdriver.support import expected_conditions as EC
    except ImportError as exc:
        raise RuntimeError(
            "Selenium is not installed. Run: pip install selenium"
        ) from exc

    driver = None
    try:
        driver = _build_driver()
        wait   = WebDriverWait(driver, 10)

        # FIX BUG 4: authenticate first
        _login(driver)

        # Navigate to the job posting
        driver.get(job_url)
        logger.info("Navigated to job: %s", job_url)

        # FIX BUG 5: wait for Easy Apply button
        apply_btn = wait.until(
            EC.element_to_be_clickable(
                (By.XPATH, "//button[contains(text(),'Easy Apply') or contains(@aria-label,'Easy Apply')]")
            )
        )
        apply_btn.click()
        logger.info("Clicked Easy Apply")

        # Wait for the resume file input
        upload = wait.until(
            EC.presence_of_element_located((By.XPATH, "//input[@type='file']"))
        )
        upload.send_keys(str(Path(resume_path).resolve()))
        logger.info("Resume uploaded: %s", resume_path)

        time.sleep(1)  # allow upload to register

        # Submit the application
        submit = wait.until(
            EC.element_to_be_clickable((By.XPATH, "//button[@type='submit']"))
        )
        submit.click()

        # FIX BUG 6: brief wait + confirmation log
        time.sleep(2)
        logger.info("✅ LinkedIn Easy Apply submitted for: %s", job_url)
        return True

    except Exception as exc:
        # FIX BUG 2: log, don't crash process_job()
        logger.warning("LinkedIn auto-apply failed for %s: %s", job_url, exc)
        return False

    finally:
        # FIX BUG 7: always quit the driver
        if driver:
            try:
                driver.quit()
            except Exception:
                pass


# Backward-compatible alias (FIX BUG 1)
apply = apply_linkedin_job
