from crewai.tools import BaseTool
from pydantic import BaseModel, Field
from typing import Type, Dict, Any, List, Optional
import json
from datetime import datetime

class JobAnalyticsInput(BaseModel):
    """Input schema for Job Search Analytics Tool."""
    jobs_data: str = Field(
        description="JSON string containing job data with fields like: id, title, company, location, match_score, visa_sponsorship, date_scraped, etc."
    )
    applications_data: Optional[str] = Field(
        default="[]",
        description="JSON string containing application data with fields like: job_id, status, date_applied, company, response_date, etc."
    )

class JobSearchAnalyticsTool(BaseTool):
    """Tool for comprehensive job search data analysis and metrics calculation."""

    name: str = "job_search_analytics_tool"
    description: str = (
        "Analyzes job search data and calculates comprehensive metrics including "
        "total jobs scraped, top matching jobs, applications submitted, match score "
        "distribution, geographic analysis, application status breakdown, visa sponsorship "
        "analysis, and success rate metrics. Provides insights and recommendations."
    )
    args_schema: Type[BaseModel] = JobAnalyticsInput

    def _run(self, jobs_data: str, applications_data: str = "[]") -> str:
        try:
            # Parse input data
            jobs = self._parse_json_data(jobs_data, "jobs")
            applications = self._parse_json_data(applications_data, "applications")
            
            # Perform comprehensive analysis
            analytics_result = {
                "analysis_date": datetime.now().isoformat(),
                "data_summary": self._get_data_summary(jobs, applications),
                "key_metrics": self._calculate_key_metrics(jobs, applications),
                "match_distribution": self._analyze_match_distribution(jobs),
                "geographic_analysis": self._analyze_geographic_data(jobs),
                "application_status": self._analyze_application_status(applications),
                "visa_sponsorship": self._analyze_visa_sponsorship(jobs),
                "success_rates": self._calculate_success_rates(jobs, applications),
                "trend_analysis": self._analyze_trends(jobs, applications),
                "insights_report": self._generate_insights_report(jobs, applications),
                "recommendations": self._generate_recommendations(jobs, applications)
            }
            
            return json.dumps(analytics_result, indent=2)
            
        except Exception as e:
            return json.dumps({
                "error": f"Analytics processing failed: {str(e)}",
                "analysis_date": datetime.now().isoformat(),
                "status": "failed"
            }, indent=2)

    def _parse_json_data(self, data_str: str, data_type: str) -> List[Dict]:
        """Parse and validate JSON data."""
        try:
            if not data_str or data_str.strip() == "":
                return []
            data = json.loads(data_str)
            if not isinstance(data, list):
                data = [data]
            return data
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON format for {data_type}: {str(e)}")

    def _get_data_summary(self, jobs: List[Dict], applications: List[Dict]) -> Dict:
        """Generate data summary statistics."""
        return {
            "total_jobs_in_dataset": len(jobs),
            "total_applications_in_dataset": len(applications),
            "data_quality": {
                "jobs_with_match_score": len([j for j in jobs if j.get('match_score') is not None]),
                "jobs_with_location": len([j for j in jobs if j.get('location')]),
                "jobs_with_company": len([j for j in jobs if j.get('company')]),
                "applications_with_status": len([a for a in applications if a.get('status')])
            }
        }

    def _calculate_key_metrics(self, jobs: List[Dict], applications: List[Dict]) -> Dict:
        """Calculate comprehensive key metrics."""
        # Top matching jobs
        top_jobs = sorted(jobs, key=lambda x: x.get('match_score', 0), reverse=True)[:10]
        top_matching = [
            {
                "title": job.get('title', 'Unknown'),
                "company": job.get('company', 'Unknown'),
                "match_score": job.get('match_score', 0),
                "location": job.get('location', 'Unknown')
            }
            for job in top_jobs
        ]
        
        # Companies applied to
        applied_companies = set()
        for app in applications:
            if app.get('company'):
                applied_companies.add(app.get('company'))
        
        return {
            "total_jobs_scraped": len(jobs),
            "total_applications_submitted": len(applications),
            "companies_applied_to": len(applied_companies),
            "unique_companies_in_dataset": len(set(job.get('company', '') for job in jobs if job.get('company'))),
            "average_match_score": self._safe_average([job.get('match_score', 0) for job in jobs if job.get('match_score') is not None]),
            "top_matching_jobs": top_matching,
            "application_rate": (len(applications) / len(jobs) * 100) if len(jobs) > 0 else 0
        }

    def _analyze_match_distribution(self, jobs: List[Dict]) -> Dict:
        """Analyze match score distribution across defined ranges."""
        ranges = {
            "90-100": 0,
            "80-89": 0,
            "70-79": 0,
            "60-69": 0,
            "<60": 0,
            "no_score": 0
        }
        
        for job in jobs:
            score = job.get('match_score')
            if score is None:
                ranges["no_score"] += 1
            elif score >= 90:
                ranges["90-100"] += 1
            elif score >= 80:
                ranges["80-89"] += 1
            elif score >= 70:
                ranges["70-79"] += 1
            elif score >= 60:
                ranges["60-69"] += 1
            else:
                ranges["<60"] += 1
        
        total_with_score = sum(ranges.values()) - ranges["no_score"]
        percentages = {}
        for range_key, count in ranges.items():
            if range_key != "no_score" and total_with_score > 0:
                percentages[f"{range_key}_percentage"] = (count / total_with_score) * 100
            else:
                percentages[f"{range_key}_percentage"] = 0
        
        return {
            "distribution_counts": ranges,
            "distribution_percentages": percentages,
            "total_jobs_with_scores": total_with_score
        }

    def _analyze_geographic_data(self, jobs: List[Dict]) -> Dict:
        """Analyze geographic distribution of jobs."""
        locations = {}
        countries = {}
        
        for job in jobs:
            location = job.get('location', 'Unknown')
            if location != 'Unknown':
                locations[location] = locations.get(location, 0) + 1
                
                # Extract country (basic logic - last part after comma or whole string)
                country = location.split(',')[-1].strip() if ',' in location else location
                countries[country] = countries.get(country, 0) + 1
        
        # Sort by frequency
        top_locations = sorted(locations.items(), key=lambda x: x[1], reverse=True)[:10]
        top_countries = sorted(countries.items(), key=lambda x: x[1], reverse=True)[:10]
        
        return {
            "total_unique_locations": len(locations),
            "total_unique_countries": len(countries),
            "top_locations": [{"location": loc, "count": count} for loc, count in top_locations],
            "top_countries": [{"country": country, "count": count} for country, count in top_countries],
            "geographic_diversity_score": len(countries) / len(jobs) * 100 if len(jobs) > 0 else 0
        }

    def _analyze_application_status(self, applications: List[Dict]) -> Dict:
        """Analyze application status breakdown."""
        status_counts = {}
        
        for app in applications:
            status = app.get('status', 'Unknown')
            status_counts[status] = status_counts.get(status, 0) + 1
        
        total_apps = len(applications)
        status_percentages = {}
        for status, count in status_counts.items():
            status_percentages[f"{status}_percentage"] = (count / total_apps * 100) if total_apps > 0 else 0
        
        return {
            "status_counts": status_counts,
            "status_percentages": status_percentages,
            "total_applications": total_apps
        }

    def _analyze_visa_sponsorship(self, jobs: List[Dict]) -> Dict:
        """Analyze visa sponsorship availability."""
        visa_stats = {
            "sponsors_visa": 0,
            "no_visa_sponsorship": 0,
            "visa_status_unknown": 0
        }
        
        for job in jobs:
            visa_sponsorship = job.get('visa_sponsorship')
            if visa_sponsorship is True or str(visa_sponsorship).lower() in ['yes', 'true', '1']:
                visa_stats["sponsors_visa"] += 1
            elif visa_sponsorship is False or str(visa_sponsorship).lower() in ['no', 'false', '0']:
                visa_stats["no_visa_sponsorship"] += 1
            else:
                visa_stats["visa_status_unknown"] += 1
        
        total_jobs = len(jobs)
        return {
            "visa_sponsorship_counts": visa_stats,
            "visa_sponsorship_rate": (visa_stats["sponsors_visa"] / total_jobs * 100) if total_jobs > 0 else 0,
            "visa_data_availability": ((visa_stats["sponsors_visa"] + visa_stats["no_visa_sponsorship"]) / total_jobs * 100) if total_jobs > 0 else 0
        }

    def _calculate_success_rates(self, jobs: List[Dict], applications: List[Dict]) -> Dict:
        """Calculate various success rate metrics."""
        total_jobs = len(jobs)
        total_applications = len(applications)
        
        # Application success metrics
        successful_apps = len([app for app in applications if app.get('status', '').lower() in ['hired', 'offer', 'accepted']])
        interviewed = len([app for app in applications if 'interview' in app.get('status', '').lower()])
        rejected = len([app for app in applications if app.get('status', '').lower() in ['rejected', 'declined']])
        
        return {
            "application_to_job_ratio": (total_applications / total_jobs) if total_jobs > 0 else 0,
            "success_rate": (successful_apps / total_applications * 100) if total_applications > 0 else 0,
            "interview_rate": (interviewed / total_applications * 100) if total_applications > 0 else 0,
            "rejection_rate": (rejected / total_applications * 100) if total_applications > 0 else 0,
            "response_rate": ((successful_apps + interviewed + rejected) / total_applications * 100) if total_applications > 0 else 0
        }

    def _analyze_trends(self, jobs: List[Dict], applications: List[Dict]) -> Dict:
        """Analyze trends over time (basic time-based analysis)."""
        try:
            # Group by date if available
            job_dates = {}
            app_dates = {}
            
            for job in jobs:
                date_str = job.get('date_scraped', job.get('date_posted', ''))
                if date_str:
                    try:
                        # Try to extract date (basic parsing)
                        date_key = date_str[:10] if len(date_str) >= 10 else date_str
                        job_dates[date_key] = job_dates.get(date_key, 0) + 1
                    except:
                        pass
            
            for app in applications:
                date_str = app.get('date_applied', '')
                if date_str:
                    try:
                        date_key = date_str[:10] if len(date_str) >= 10 else date_str
                        app_dates[date_key] = app_dates.get(date_key, 0) + 1
                    except:
                        pass
            
            return {
                "jobs_over_time": dict(sorted(job_dates.items())),
                "applications_over_time": dict(sorted(app_dates.items())),
                "trend_summary": f"Job data spans {len(job_dates)} unique dates, Applications span {len(app_dates)} unique dates"
            }
            
        except Exception:
            return {
                "jobs_over_time": {},
                "applications_over_time": {},
                "trend_summary": "Trend analysis unavailable due to date format issues"
            }

    def _generate_insights_report(self, jobs: List[Dict], applications: List[Dict]) -> List[str]:
        """Generate strategic insights based on the data analysis."""
        insights = []
        
        # Application rate insight
        if len(jobs) > 0:
            app_rate = len(applications) / len(jobs) * 100
            if app_rate < 10:
                insights.append("Low application rate detected. Consider applying to more positions that match your criteria.")
            elif app_rate > 50:
                insights.append("High application rate detected. Focus on quality over quantity for better results.")
        
        # Match score insight
        high_match_jobs = len([j for j in jobs if j.get('match_score', 0) >= 80])
        if high_match_jobs > 0 and len(applications) > 0:
            high_match_apps = len([a for a in applications if any(j.get('id') == a.get('job_id') and j.get('match_score', 0) >= 80 for j in jobs)])
            if high_match_apps / high_match_jobs < 0.5:
                insights.append("Many high-matching jobs remain unapplied. Prioritize applications to jobs with 80+ match scores.")
        
        # Geographic diversity
        unique_locations = len(set(job.get('location', '') for job in jobs if job.get('location')))
        if unique_locations > 20:
            insights.append("High geographic diversity in job search. Consider focusing on preferred locations for better targeting.")
        
        # Visa sponsorship insight
        visa_jobs = len([j for j in jobs if j.get('visa_sponsorship')])
        if visa_jobs > 0:
            insights.append(f"{visa_jobs} jobs offer visa sponsorship, representing potential opportunities for international candidates.")
        
        return insights

    def _generate_recommendations(self, jobs: List[Dict], applications: List[Dict]) -> List[str]:
        """Generate actionable recommendations for job search optimization."""
        recommendations = []
        
        # Based on success rates
        if len(applications) > 0:
            success_rate = len([app for app in applications if app.get('status', '').lower() in ['hired', 'offer', 'accepted']]) / len(applications) * 100
            if success_rate < 5:
                recommendations.append("Consider revising your application strategy, resume, or targeting criteria to improve success rates.")
        
        # Based on match scores
        avg_match = self._safe_average([job.get('match_score', 0) for job in jobs if job.get('match_score') is not None])
        if avg_match < 70:
            recommendations.append("Average match score is below 70%. Refine your job search criteria to find more relevant positions.")
        
        # Application volume recommendation
        if len(jobs) > 100 and len(applications) < 20:
            recommendations.append("Consider increasing application volume. With many available jobs, applying to more positions could improve outcomes.")
        
        # Geographic focus
        locations = set(job.get('location', '') for job in jobs if job.get('location'))
        if len(locations) > 30:
            recommendations.append("Consider focusing on specific geographic regions to improve networking and local market knowledge.")
        
        return recommendations

    def _safe_average(self, values: List[float]) -> float:
        """Calculate average safely, handling empty lists."""
        return sum(values) / len(values) if values else 0.0