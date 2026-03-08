from crewai.tools import BaseTool
from pydantic import BaseModel, Field
from typing import Type, Dict, Any, List, Optional
import requests
import json
import time
import re
from datetime import datetime

class GoogleJobsScraperInput(BaseModel):
    """Input schema for Google Jobs Scraper Tool."""
    job_title: str = Field(..., description="The job title to search for (e.g., 'Data Analyst', 'Business Analyst')")
    location: str = Field(..., description="Location to search jobs in (e.g., 'India', 'Germany', 'Remote')")
    experience_level: Optional[str] = Field(default=None, description="Experience level filter (e.g., 'entry_level', 'mid_level', 'senior_level')")
    max_results: Optional[int] = Field(default=50, description="Maximum number of jobs to retrieve (default: 50)")

class GoogleJobsScraperTool(BaseTool):
    """Tool for scraping job listings from Google Jobs using SerpAPI."""

    name: str = "google_jobs_scraper"
    description: str = (
        "Scrapes job listings from Google Jobs using SerpAPI. "
        "Searches for jobs by title and location, extracts detailed information "
        "including job description, salary, required skills, and returns structured JSON data. "
        "Handles pagination and includes comprehensive error handling."
    )
    args_schema: Type[BaseModel] = GoogleJobsScraperInput

    def _run(self, job_title: str, location: str, experience_level: Optional[str] = None, max_results: int = 50) -> str:
        """
        Scrape job listings from Google Jobs using SerpAPI.
        
        Args:
            job_title: Job title to search for
            location: Location to search in
            experience_level: Experience level filter
            max_results: Maximum number of results to return
            
        Returns:
            JSON string containing structured job data
        """
        try:
            import os
            
            # Get API key from environment
            api_key = os.getenv('SERPER_API_KEY')
            if not api_key:
                return json.dumps({
                    "error": "SERPER_API_KEY environment variable not found. Please set your SerpAPI key.",
                    "jobs": [],
                    "total_found": 0
                })

            all_jobs = []
            page = 1
            jobs_per_page = 10  # SerpAPI typically returns 10 jobs per page
            max_pages = min(5, (max_results // jobs_per_page) + 1)  # Limit to 5 pages max
            
            # Target skills to extract from descriptions
            target_skills = [
                'sql', 'python', 'power bi', 'tableau', 'excel', 'r programming',
                'data visualization', 'analytics', 'statistics', 'machine learning',
                'etl', 'database', 'reporting', 'dashboards', 'business intelligence'
            ]

            for page_num in range(1, max_pages + 1):
                try:
                    # Build search query
                    query = f"{job_title} jobs"
                    
                    # Prepare API parameters
                    params = {
                        'engine': 'google_jobs',
                        'q': query,
                        'location': location,
                        'api_key': api_key,
                        'start': (page_num - 1) * jobs_per_page
                    }
                    
                    # Add experience level filter if provided
                    if experience_level:
                        params['experience_level'] = experience_level

                    # Make API request
                    response = requests.get('https://serpapi.com/search', params=params, timeout=30)
                    response.raise_for_status()
                    
                    data = response.json()
                    
                    # Check for API errors
                    if 'error' in data:
                        return json.dumps({
                            "error": f"SerpAPI Error: {data['error']}",
                            "jobs": all_jobs,
                            "total_found": len(all_jobs)
                        })
                    
                    # Extract jobs from response
                    jobs_data = data.get('jobs_results', [])
                    
                    if not jobs_data:
                        break  # No more jobs found
                    
                    for job in jobs_data:
                        try:
                            # Extract basic job information
                            job_info = {
                                "job_title": job.get('title', '').strip(),
                                "company": job.get('company_name', '').strip(),
                                "location": job.get('location', '').strip(),
                                "job_description": job.get('description', '').strip(),
                                "salary": self._extract_salary(job),
                                "job_link": job.get('share_link', ''),
                                "source_platform": "Google Jobs",
                                "posted_time": self._extract_posted_time(job),
                                "required_skills": self._extract_skills(job.get('description', ''), target_skills),
                                "experience_level": job.get('detected_extensions', {}).get('experience_level', ''),
                                "job_type": job.get('detected_extensions', {}).get('schedule_type', ''),
                                "benefits": job.get('detected_extensions', {}).get('benefits', [])
                            }
                            
                            # Additional metadata
                            job_info['scraped_at'] = datetime.now().isoformat()
                            job_info['search_query'] = query
                            job_info['search_location'] = location
                            
                            all_jobs.append(job_info)
                            
                        except Exception as e:
                            print(f"Error processing individual job: {str(e)}")
                            continue
                    
                    # Rate limiting - be respectful to the API
                    time.sleep(1)
                    
                    # Check if we have enough results
                    if len(all_jobs) >= max_results:
                        break
                        
                except requests.exceptions.RequestException as e:
                    return json.dumps({
                        "error": f"Network error on page {page_num}: {str(e)}",
                        "jobs": all_jobs,
                        "total_found": len(all_jobs)
                    })
                except Exception as e:
                    print(f"Error on page {page_num}: {str(e)}")
                    continue

            # Limit results to requested maximum
            all_jobs = all_jobs[:max_results]
            
            # Prepare final response
            result = {
                "success": True,
                "jobs": all_jobs,
                "total_found": len(all_jobs),
                "search_parameters": {
                    "job_title": job_title,
                    "location": location,
                    "experience_level": experience_level,
                    "max_results": max_results
                },
                "scraped_at": datetime.now().isoformat()
            }
            
            return json.dumps(result, indent=2, ensure_ascii=False)
            
        except Exception as e:
            error_result = {
                "error": f"Unexpected error: {str(e)}",
                "jobs": [],
                "total_found": 0
            }
            return json.dumps(error_result)

    def _extract_salary(self, job_data: Dict[str, Any]) -> Optional[str]:
        """Extract salary information from job data."""
        try:
            salary_info = job_data.get('detected_extensions', {})
            
            # Try different salary fields
            salary_fields = ['salary', 'posted_at', 'schedule_type']
            for field in salary_fields:
                if field in salary_info and 'salary' in str(salary_info[field]).lower():
                    return salary_info[field]
            
            # Check description for salary information
            description = job_data.get('description', '')
            salary_patterns = [
                r'\$\d+,?\d*\s*-?\s*\$?\d*,?\d*\s*(?:per\s+)?(?:year|annually|yr)',
                r'\$\d+,?\d*k?\s*-?\s*\$?\d*,?\d*k?',
                r'\d+,?\d*\s*-?\s*\d+,?\d*\s*(?:USD|EUR|GBP|INR)',
            ]
            
            for pattern in salary_patterns:
                match = re.search(pattern, description, re.IGNORECASE)
                if match:
                    return match.group().strip()
            
            return None
            
        except Exception:
            return None

    def _extract_posted_time(self, job_data: Dict[str, Any]) -> Optional[str]:
        """Extract posted time from job data."""
        try:
            # Try detected extensions first
            extensions = job_data.get('detected_extensions', {})
            if 'posted_at' in extensions:
                return extensions['posted_at']
            
            # Try other fields
            return job_data.get('posted_at', None)
            
        except Exception:
            return None

    def _extract_skills(self, description: str, target_skills: List[str]) -> List[str]:
        """Extract required skills from job description."""
        if not description:
            return []
        
        found_skills = []
        description_lower = description.lower()
        
        for skill in target_skills:
            # Use word boundaries to avoid partial matches
            pattern = r'\b' + re.escape(skill.lower()) + r'\b'
            if re.search(pattern, description_lower):
                # Add the skill in proper case
                found_skills.append(skill.title())
        
        return sorted(list(set(found_skills)))