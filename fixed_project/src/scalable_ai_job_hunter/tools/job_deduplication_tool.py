from crewai.tools import BaseTool
from pydantic import BaseModel, Field
from typing import Type, Dict, Any, List, Union
import hashlib
import re
import difflib
import json
from datetime import datetime

class JobDeduplicationRequest(BaseModel):
    """Input schema for Job Deduplication Tool."""
    action: str = Field(..., description="Action to perform: 'generate_hash', 'normalize_job', 'detect_duplicates', 'merge_duplicates', 'deduplicate_batch', 'calculate_similarity', or 'generate_report'")
    jobs_data: Union[List[Dict[str, Any]], Dict[str, Any], str] = Field(..., description="Job data as list of jobs, single job dict, or JSON string")
    company: str = Field(default="", description="Company name (for generate_hash action)")
    job_title: str = Field(default="", description="Job title (for generate_hash action)")
    location: str = Field(default="", description="Job location (for generate_hash action)")
    job1: Dict[str, Any] = Field(default_factory=dict, description="First job for similarity comparison")
    job2: Dict[str, Any] = Field(default_factory=dict, description="Second job for similarity comparison")
    before_jobs: List[Dict[str, Any]] = Field(default_factory=list, description="Jobs before deduplication (for report)")
    after_jobs: List[Dict[str, Any]] = Field(default_factory=list, description="Jobs after deduplication (for report)")

class JobDeduplicationTool(BaseTool):
    """Advanced tool for job deduplication and hashing with sophisticated normalization and similarity matching."""

    name: str = "job_deduplication_tool"
    description: str = (
        "Advanced job deduplication and hashing tool that can generate unique job hashes, "
        "normalize job data, detect duplicates, merge duplicate information, process large "
        "job batches, calculate similarity scores, and generate deduplication reports. "
        "Handles company name variations, job title normalization, and location standardization."
    )
    args_schema: Type[BaseModel] = JobDeduplicationRequest

    def _normalize_company_name(self, company: str) -> str:
        """Normalize company names to handle variations."""
        if not company:
            return ""
        
        # Convert to lowercase and strip whitespace
        normalized = company.lower().strip()
        
        # Remove common suffixes
        suffixes = ['inc', 'inc.', 'llc', 'ltd', 'ltd.', 'corp', 'corp.', 
                   'corporation', 'company', 'co', 'co.', 'limited']
        for suffix in suffixes:
            if normalized.endswith(f' {suffix}'):
                normalized = normalized[:-len(suffix)-1].strip()
        
        # Remove special characters and extra spaces
        normalized = re.sub(r'[^\w\s]', ' ', normalized)
        normalized = re.sub(r'\s+', ' ', normalized).strip()
        
        return normalized

    def _normalize_job_title(self, job_title: str) -> str:
        """Normalize job titles to handle variations."""
        if not job_title:
            return ""
        
        # Convert to lowercase and strip
        normalized = job_title.lower().strip()
        
        # Normalize common abbreviations
        abbreviations = {
            'sr.': 'senior', 'sr': 'senior', 'jr.': 'junior', 'jr': 'junior',
            'mgr': 'manager', 'mgr.': 'manager', 'dev': 'developer',
            'eng': 'engineer', 'eng.': 'engineer', 'assoc': 'associate',
            'assoc.': 'associate', 'asst': 'assistant', 'asst.': 'assistant'
        }
        
        for abbrev, full in abbreviations.items():
            normalized = re.sub(rf'\b{re.escape(abbrev)}\b', full, normalized)
        
        # Remove extra spaces and special characters
        normalized = re.sub(r'[^\w\s]', ' ', normalized)
        normalized = re.sub(r'\s+', ' ', normalized).strip()
        
        return normalized

    def _normalize_location(self, location: str) -> str:
        """Normalize location names to handle variations."""
        if not location:
            return ""
        
        # Convert to lowercase and strip
        normalized = location.lower().strip()
        
        # Common location mappings
        location_mappings = {
            'nyc': 'new york city', 'ny': 'new york',
            'sf': 'san francisco', 'la': 'los angeles',
            'dc': 'washington dc', 'chi': 'chicago',
            'phx': 'phoenix', 'sea': 'seattle'
        }
        
        for abbrev, full in location_mappings.items():
            if normalized == abbrev or normalized.startswith(f'{abbrev},'):
                normalized = normalized.replace(abbrev, full, 1)
        
        # Remove extra spaces and normalize punctuation
        normalized = re.sub(r'[,\s]+', ' ', normalized).strip()
        
        return normalized

    def _generate_job_hash(self, company: str, job_title: str, location: str) -> str:
        """Generate unique job hash from normalized company, job title, and location."""
        try:
            # Normalize all components
            norm_company = self._normalize_company_name(company)
            norm_title = self._normalize_job_title(job_title)
            norm_location = self._normalize_location(location)
            
            # Create hash string
            hash_string = f"{norm_company}|{norm_title}|{norm_location}"
            
            # Generate SHA-256 hash
            hash_object = hashlib.sha256(hash_string.encode('utf-8'))
            return hash_object.hexdigest()
            
        except Exception as e:
            return f"Error generating hash: {str(e)}"

    def _normalize_job_data(self, job_record: Dict[str, Any]) -> Dict[str, Any]:
        """Normalize job record data before processing."""
        try:
            normalized = job_record.copy()
            
            # Normalize key fields if they exist
            if 'company' in normalized:
                normalized['company_normalized'] = self._normalize_company_name(normalized['company'])
            if 'job_title' in normalized:
                normalized['job_title_normalized'] = self._normalize_job_title(normalized['job_title'])
            if 'location' in normalized:
                normalized['location_normalized'] = self._normalize_location(normalized['location'])
            
            # Generate hash
            company = normalized.get('company', '')
            job_title = normalized.get('job_title', '')
            location = normalized.get('location', '')
            normalized['job_hash'] = self._generate_job_hash(company, job_title, location)
            
            return normalized
            
        except Exception as e:
            return {"error": f"Error normalizing job data: {str(e)}"}

    def _calculate_similarity_score(self, job1: Dict[str, Any], job2: Dict[str, Any]) -> float:
        """Calculate similarity score between two jobs using string matching."""
        try:
            scores = []
            
            # Compare companies
            company1 = self._normalize_company_name(job1.get('company', ''))
            company2 = self._normalize_company_name(job2.get('company', ''))
            if company1 and company2:
                company_score = difflib.SequenceMatcher(None, company1, company2).ratio()
                scores.append(company_score * 0.3)  # 30% weight
            
            # Compare job titles
            title1 = self._normalize_job_title(job1.get('job_title', ''))
            title2 = self._normalize_job_title(job2.get('job_title', ''))
            if title1 and title2:
                title_score = difflib.SequenceMatcher(None, title1, title2).ratio()
                scores.append(title_score * 0.5)  # 50% weight
            
            # Compare locations
            location1 = self._normalize_location(job1.get('location', ''))
            location2 = self._normalize_location(job2.get('location', ''))
            if location1 and location2:
                location_score = difflib.SequenceMatcher(None, location1, location2).ratio()
                scores.append(location_score * 0.2)  # 20% weight
            
            return sum(scores) if scores else 0.0
            
        except Exception as e:
            return 0.0

    def _detect_duplicates(self, jobs_list: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """Detect duplicates in job list based on hash and similarity."""
        try:
            # First normalize all jobs
            normalized_jobs = [self._normalize_job_data(job) for job in jobs_list]
            
            # Group by exact hash matches
            hash_groups = {}
            for job in normalized_jobs:
                job_hash = job.get('job_hash', '')
                if job_hash not in hash_groups:
                    hash_groups[job_hash] = []
                hash_groups[job_hash].append(job)
            
            # Find groups with duplicates
            duplicate_groups = {k: v for k, v in hash_groups.items() if len(v) > 1}
            
            # Also check for high similarity matches (threshold 0.85)
            similarity_threshold = 0.85
            all_jobs = list(hash_groups.values())
            
            for i in range(len(normalized_jobs)):
                for j in range(i + 1, len(normalized_jobs)):
                    job1, job2 = normalized_jobs[i], normalized_jobs[j]
                    if job1.get('job_hash') != job2.get('job_hash'):
                        similarity = self._calculate_similarity_score(job1, job2)
                        if similarity >= similarity_threshold:
                            similar_key = f"similar_{i}_{j}"
                            duplicate_groups[similar_key] = [job1, job2]
            
            return duplicate_groups
            
        except Exception as e:
            return {"error": f"Error detecting duplicates: {str(e)}"}

    def _merge_duplicate_jobs(self, job_records: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Merge duplicate job information, preserving the best data."""
        try:
            if not job_records:
                return {}
            
            # Start with first job as base
            merged = job_records[0].copy()
            
            # Merge fields from other jobs
            for job in job_records[1:]:
                for key, value in job.items():
                    if key not in merged or not merged[key]:
                        merged[key] = value
                    elif value and len(str(value)) > len(str(merged[key])):
                        # Keep longer, more detailed value
                        merged[key] = value
            
            # Add metadata about merge
            merged['merged_from_count'] = len(job_records)
            merged['merge_timestamp'] = datetime.now().isoformat()
            
            return merged
            
        except Exception as e:
            return {"error": f"Error merging jobs: {str(e)}"}

    def _deduplicate_jobs_batch(self, jobs_list: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Process large job batches for deduplication."""
        try:
            original_count = len(jobs_list)
            
            # Detect duplicates
            duplicate_groups = self._detect_duplicates(jobs_list)
            
            # Merge duplicates and create deduplicated list
            deduplicated_jobs = []
            processed_indices = set()
            
            # Process duplicate groups
            for group_key, group_jobs in duplicate_groups.items():
                if not group_key.startswith('error'):
                    merged_job = self._merge_duplicate_jobs(group_jobs)
                    deduplicated_jobs.append(merged_job)
                    
                    # Mark these jobs as processed
                    for job in group_jobs:
                        for i, original_job in enumerate(jobs_list):
                            if (original_job.get('company') == job.get('company') and 
                                original_job.get('job_title') == job.get('job_title') and
                                original_job.get('location') == job.get('location')):
                                processed_indices.add(i)
            
            # Add remaining non-duplicate jobs
            for i, job in enumerate(jobs_list):
                if i not in processed_indices:
                    normalized_job = self._normalize_job_data(job)
                    deduplicated_jobs.append(normalized_job)
            
            final_count = len(deduplicated_jobs)
            
            return {
                "deduplicated_jobs": deduplicated_jobs,
                "original_count": original_count,
                "final_count": final_count,
                "duplicates_removed": original_count - final_count,
                "deduplication_rate": round((original_count - final_count) / original_count * 100, 2) if original_count > 0 else 0
            }
            
        except Exception as e:
            return {"error": f"Error in batch deduplication: {str(e)}"}

    def _generate_deduplication_report(self, before_jobs: List[Dict[str, Any]], after_jobs: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Generate analytics report for deduplication process."""
        try:
            before_count = len(before_jobs)
            after_count = len(after_jobs)
            duplicates_removed = before_count - after_count
            
            # Calculate deduplication rate
            deduplication_rate = round(duplicates_removed / before_count * 100, 2) if before_count > 0 else 0
            
            # Analyze companies
            before_companies = set(job.get('company', '') for job in before_jobs)
            after_companies = set(job.get('company', '') for job in after_jobs)
            
            # Analyze locations
            before_locations = set(job.get('location', '') for job in before_jobs)
            after_locations = set(job.get('location', '') for job in after_jobs)
            
            report = {
                "summary": {
                    "jobs_before": before_count,
                    "jobs_after": after_count,
                    "duplicates_removed": duplicates_removed,
                    "deduplication_rate": f"{deduplication_rate}%"
                },
                "company_analysis": {
                    "unique_companies_before": len(before_companies),
                    "unique_companies_after": len(after_companies),
                    "company_consolidation": len(before_companies) - len(after_companies)
                },
                "location_analysis": {
                    "unique_locations_before": len(before_locations),
                    "unique_locations_after": len(after_locations),
                    "location_consolidation": len(before_locations) - len(after_locations)
                },
                "efficiency_metrics": {
                    "processing_efficiency": f"{round(after_count/before_count*100, 2)}%" if before_count > 0 else "0%",
                    "data_reduction": f"{round(duplicates_removed/before_count*100, 2)}%" if before_count > 0 else "0%"
                },
                "report_timestamp": datetime.now().isoformat()
            }
            
            return report
            
        except Exception as e:
            return {"error": f"Error generating report: {str(e)}"}

    def _run(self, action: str, jobs_data: Union[List[Dict[str, Any]], Dict[str, Any], str], 
            company: str = "", job_title: str = "", location: str = "",
            job1: Dict[str, Any] = None, job2: Dict[str, Any] = None,
            before_jobs: List[Dict[str, Any]] = None, after_jobs: List[Dict[str, Any]] = None) -> str:
        """Execute the specified job deduplication action."""
        try:
            # Parse JSON string if provided
            if isinstance(jobs_data, str):
                try:
                    jobs_data = json.loads(jobs_data)
                except json.JSONDecodeError:
                    return json.dumps({"error": "Invalid JSON format in jobs_data"})
            
            # Route to appropriate function based on action
            if action == "generate_hash":
                result = self._generate_job_hash(company, job_title, location)
                return json.dumps({"job_hash": result})
                
            elif action == "normalize_job":
                if isinstance(jobs_data, dict):
                    result = self._normalize_job_data(jobs_data)
                else:
                    result = {"error": "Single job dict required for normalize_job action"}
                return json.dumps(result)
                
            elif action == "detect_duplicates":
                if isinstance(jobs_data, list):
                    result = self._detect_duplicates(jobs_data)
                else:
                    result = {"error": "List of jobs required for detect_duplicates action"}
                return json.dumps(result, default=str)
                
            elif action == "merge_duplicates":
                if isinstance(jobs_data, list):
                    result = self._merge_duplicate_jobs(jobs_data)
                else:
                    result = {"error": "List of jobs required for merge_duplicates action"}
                return json.dumps(result, default=str)
                
            elif action == "deduplicate_batch":
                if isinstance(jobs_data, list):
                    result = self._deduplicate_jobs_batch(jobs_data)
                else:
                    result = {"error": "List of jobs required for deduplicate_batch action"}
                return json.dumps(result, default=str)
                
            elif action == "calculate_similarity":
                if job1 and job2:
                    result = self._calculate_similarity_score(job1, job2)
                    return json.dumps({"similarity_score": round(result, 4)})
                else:
                    return json.dumps({"error": "Both job1 and job2 required for similarity calculation"})
                
            elif action == "generate_report":
                if before_jobs and after_jobs:
                    result = self._generate_deduplication_report(before_jobs, after_jobs)
                else:
                    result = {"error": "Both before_jobs and after_jobs required for report generation"}
                return json.dumps(result, default=str)
                
            else:
                return json.dumps({"error": f"Unknown action: {action}. Available actions: generate_hash, normalize_job, detect_duplicates, merge_duplicates, deduplicate_batch, calculate_similarity, generate_report"})
                
        except Exception as e:
            return json.dumps({"error": f"Unexpected error: {str(e)}"})