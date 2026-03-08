from crewai.tools import BaseTool
from pydantic import BaseModel, Field
from typing import Type, Dict, Any, List, Optional
import re
import json


class ResumeGenerationRequest(BaseModel):
    """Input schema for Resume Template System Tool."""
    template_type: str = Field(
        ...,
        description="Type of resume template: 'data_analyst', 'business_analyst', 'powerbi_developer', or 'analytics_engineer'"
    )
    job_title: str = Field(..., description="Target job title for the resume")
    job_description: str = Field(..., description="Job description to tailor the resume against")
    country_code: str = Field(
        default="US",
        description="Country code for formatting (US, UK, EU, CA, IN)"
    )
    company_name: Optional[str] = Field(
        default=None,
        description="Target company name for customization"
    )
    additional_keywords: Optional[str] = Field(
        default=None,
        description="Additional keywords to include (comma-separated)"
    )


class ResumeTemplateSystem(BaseTool):
    """Tool for generating tailored, ATS-optimized resumes using pre-built templates."""

    name: str = "resume_template_system"
    description: str = (
        "Generates tailored, ATS-optimized resumes for different analytical roles using "
        "pre-built templates, keyword injection, and country-specific formatting. "
        "Supports Data Analyst, Business Analyst, Power BI Developer, and Analytics Engineer roles."
    )
    args_schema: Type[BaseModel] = ResumeGenerationRequest

    # Candidate info as a proper Pydantic field with default value (no __init__ needed)
    candidate_info: Dict[str, Any] = {
        "name": "Arnab Mondal",
        "current_role": "Data Analyst at Cognizant (Oct 2021-present)",
        "education": "MCA from University of Mysore",
        "experience_years": "4+",
        "core_skills": ["SQL", "Python", "Power BI", "Tableau", "Azure Databricks", "Excel"],
        "projects": ["Data quality monitoring", "Retail analytics", "Healthcare analytics"],
        "achievements": [
            "25% improvement in data accuracy",
            "40% faster reporting processes",
            "15% revenue increase through analytics insights"
        ]
    }

    def _run(self, template_type: str, job_title: str, job_description: str,
             country_code: str = "US", company_name: Optional[str] = None,
             additional_keywords: Optional[str] = None) -> str:
        """Generate a tailored resume based on the specified template and requirements."""

        try:
            # Validate template type
            valid_templates = ["data_analyst", "business_analyst", "powerbi_developer", "analytics_engineer"]
            if template_type.lower() not in valid_templates:
                return json.dumps({
                    "error": f"Invalid template type. Choose from: {', '.join(valid_templates)}"
                })

            # Create base template
            base_template = self._create_base_template(template_type.lower())

            # Extract keywords from job description
            job_keywords = self._extract_job_keywords(job_description)

            # Add additional keywords if provided
            if additional_keywords:
                extra_kw = [kw.strip() for kw in additional_keywords.split(",")]
                job_keywords.extend(extra_kw)

            # Optimize template for the specific role
            optimized_template = self._optimize_for_role(base_template, job_title, job_description)

            # Inject keywords strategically
            keyword_optimized = self._inject_keywords(optimized_template, job_keywords)

            # Format for specific country
            country_formatted = self._format_for_country(keyword_optimized, country_code.upper())

            # Generate final tailored resume
            final_resume = self._generate_tailored_resume(country_formatted, job_title, company_name)

            # Validate ATS compatibility
            ats_score = self._validate_ats_compatibility(final_resume)

            result = {
                "resume": final_resume,
                "ats_compatibility_score": ats_score,
                "keywords_included": job_keywords[:10],
                "template_used": template_type,
                "country_format": country_code.upper()
            }

            return json.dumps(result, indent=2)

        except Exception as e:
            return json.dumps({"error": f"Error generating resume: {str(e)}"})

    def _create_base_template(self, template_type: str) -> Dict[str, Any]:
        """Create base resume templates for different roles."""

        templates = {
            "data_analyst": {
                "summary": "Results-driven Data Analyst with 4+ years of experience in transforming complex datasets into actionable business insights. Expertise in SQL, Python, and advanced analytics tools with proven track record of improving data accuracy and reporting efficiency.",
                "key_skills": ["SQL", "Python", "Data Analysis", "Statistical Modeling", "Data Visualization", "ETL Processes"],
                "experience_focus": "data analysis, statistical modeling, business intelligence",
                "technical_emphasis": ["SQL", "Python", "Excel", "Power BI", "Tableau"],
                "project_types": ["Data Quality", "Business Intelligence", "Predictive Analytics"]
            },
            "business_analyst": {
                "summary": "Strategic Business Analyst with 4+ years of experience bridging business requirements and technical solutions. Skilled in stakeholder management, process optimization, and data-driven decision making.",
                "key_skills": ["Business Analysis", "Requirements Gathering", "Process Improvement", "Stakeholder Management", "Data Analysis", "Documentation"],
                "experience_focus": "business process analysis, requirements engineering, stakeholder collaboration",
                "technical_emphasis": ["SQL", "Excel", "Power BI", "Process Modeling"],
                "project_types": ["Process Optimization", "Requirements Analysis", "Business Intelligence"]
            },
            "powerbi_developer": {
                "summary": "Experienced Power BI Developer with 4+ years of expertise in creating comprehensive business intelligence solutions. Specialized in DAX, data modeling, and interactive dashboard development.",
                "key_skills": ["Power BI", "DAX", "Data Modeling", "ETL Development", "Dashboard Design", "SQL"],
                "experience_focus": "Power BI development, dashboard creation, data modeling",
                "technical_emphasis": ["Power BI", "DAX", "SQL", "Azure", "Excel", "Power Query"],
                "project_types": ["Dashboard Development", "BI Solutions", "Data Modeling"]
            },
            "analytics_engineer": {
                "summary": "Versatile Analytics Engineer with 4+ years of experience in designing and implementing scalable analytics infrastructure. Expert in data pipeline development, cloud platforms, and advanced analytics.",
                "key_skills": ["Data Engineering", "Python", "SQL", "Cloud Platforms", "ETL/ELT", "Data Pipeline Development"],
                "experience_focus": "analytics engineering, data pipeline development, cloud analytics",
                "technical_emphasis": ["Python", "SQL", "Azure Databricks", "ETL", "Data Pipelines"],
                "project_types": ["Data Pipeline Engineering", "Analytics Infrastructure", "Cloud Migration"]
            }
        }

        return templates.get(template_type, templates["data_analyst"])

    def _extract_job_keywords(self, job_description: str) -> List[str]:
        """Extract relevant keywords from job description."""

        tech_keywords = [
            "SQL", "Python", "R", "Power BI", "Tableau", "Excel", "Azure", "AWS", "ETL", "DAX",
            "machine learning", "data visualization", "business intelligence", "analytics",
            "statistics", "modeling", "dashboard", "reporting", "database", "data warehouse"
        ]

        business_keywords = [
            "analysis", "insights", "stakeholder", "requirements", "process improvement",
            "KPI", "metrics", "performance", "optimization", "strategy", "forecasting",
            "trend analysis", "data quality", "governance", "compliance"
        ]

        all_keywords = tech_keywords + business_keywords
        found_keywords = []
        job_desc_lower = job_description.lower()

        for keyword in all_keywords:
            if keyword.lower() in job_desc_lower:
                found_keywords.append(keyword)

        unique_keywords = list(set(found_keywords))
        return unique_keywords[:15]

    def _inject_keywords(self, template: Dict[str, Any], keywords: List[str]) -> Dict[str, Any]:
        """Strategically inject keywords into the template."""

        enhanced_template = template.copy()

        summary = enhanced_template["summary"]
        for keyword in keywords[:5]:
            if keyword.lower() not in summary.lower():
                summary += f" Experienced with {keyword}."
        enhanced_template["summary"] = summary

        current_skills = enhanced_template["key_skills"]
        for keyword in keywords:
            if keyword not in current_skills and len(current_skills) < 12:
                current_skills.append(keyword)
        enhanced_template["key_skills"] = current_skills

        tech_skills = enhanced_template["technical_emphasis"]
        for keyword in keywords:
            if any(tech in keyword.lower() for tech in ["sql", "python", "power", "tableau", "azure", "aws"]):
                if keyword not in tech_skills and len(tech_skills) < 8:
                    tech_skills.append(keyword)
        enhanced_template["technical_emphasis"] = tech_skills

        return enhanced_template

    def _optimize_for_role(self, template: Dict[str, Any], job_title: str, job_description: str) -> Dict[str, Any]:
        """Optimize template based on specific job requirements."""

        optimized = template.copy()

        if "senior" in job_title.lower():
            optimized["summary"] = optimized["summary"].replace("4+ years", "4+ years of senior-level")

        if "lead" in job_title.lower() or "manager" in job_title.lower():
            optimized["summary"] += " Proven leadership experience in managing analytical teams and projects."

        jd_lower = job_description.lower()
        if "machine learning" in jd_lower or " ml " in jd_lower:
            optimized["experience_focus"] += ", machine learning implementation"

        if "cloud" in jd_lower:
            optimized["experience_focus"] += ", cloud analytics solutions"

        if "automation" in jd_lower:
            optimized["experience_focus"] += ", process automation"

        return optimized

    def _format_for_country(self, resume_data: Dict[str, Any], country_code: str) -> Dict[str, Any]:
        """Apply country-specific formatting rules."""

        formatted = resume_data.copy()

        if country_code == "US":
            formatted["format_style"] = "achievement_focused"
            formatted["date_format"] = "MM/YYYY"
        elif country_code == "UK":
            formatted["format_style"] = "formal_uk"
            formatted["date_format"] = "MM/YYYY"
            formatted["include_personal_statement"] = True
        elif country_code == "EU":
            formatted["format_style"] = "detailed_european"
            formatted["date_format"] = "MM.YYYY"
            formatted["include_language_section"] = True
        elif country_code == "CA":
            formatted["format_style"] = "detailed_achievement"
            formatted["date_format"] = "MM/YYYY"
        elif country_code == "IN":
            formatted["format_style"] = "academic_detailed"
            formatted["date_format"] = "MM/YYYY"
            formatted["include_academic_details"] = True

        return formatted

    def _generate_tailored_resume(self, template: Dict[str, Any], job_title: str, company_name: Optional[str]) -> str:
        """Generate the final tailored resume content."""

        candidate = self.candidate_info

        resume = f"""
ARNAB MONDAL
Data Analytics Professional
Email: arnab.mondal@email.com | Phone: +91-XXXXXXXXXX | LinkedIn: linkedin.com/in/arnabmondal

PROFESSIONAL SUMMARY
{template['summary']}

CORE COMPETENCIES
{' • '.join(template['key_skills'])}

PROFESSIONAL EXPERIENCE

Data Analyst | Cognizant Technology Solutions | October 2021 - Present
• Developed and maintained comprehensive data analysis frameworks improving data accuracy by 25%
• Implemented automated reporting solutions resulting in 40% faster report generation
• Collaborated with cross-functional teams to deliver analytics insights driving 15% revenue increase
• Utilized {', '.join(template['technical_emphasis'][:4])} for advanced data analysis and visualization
• Led data quality monitoring initiatives across multiple client projects
• Experience in {template['experience_focus']}

Previous Experience (2020-2021)
• Junior Data Analyst role with focus on {template['experience_focus']}
• Gained expertise in {', '.join(template['technical_emphasis'][:3])}

TECHNICAL SKILLS
• Programming: {', '.join([s for s in template['technical_emphasis'] if s.lower() in ['python', 'sql', 'r']]) or 'Python, SQL'}
• Visualization: {', '.join([s for s in template['technical_emphasis'] if 'power' in s.lower() or 'tableau' in s.lower()]) or 'Power BI, Tableau'}
• Database: SQL Server, MySQL, Azure Databricks
• Cloud Platforms: Microsoft Azure, AWS (Basic)
• Other Tools: Excel (Advanced), Git, JIRA

KEY PROJECTS
• Data Quality Monitoring System: Implemented automated data validation improving accuracy by 25%
• Retail Analytics Dashboard: Created comprehensive Power BI solution for sales performance tracking
• Healthcare Analytics: Developed predictive models for patient outcome analysis

EDUCATION
Master of Computer Applications (MCA)
University of Mysore | Graduated: 2020

ACHIEVEMENTS
• Improved data accuracy by 25% through implementation of robust validation frameworks
• Accelerated reporting processes by 40% through automation initiatives
• Contributed to 15% revenue increase through actionable analytics insights
• Recognized for excellence in cross-functional collaboration and stakeholder management
"""

        if company_name:
            resume += f"\nTARGET ROLE ALIGNMENT\nSeeking {job_title} position at {company_name} to leverage analytical expertise and drive data-driven decision making.\n"

        return resume.strip()

    def _validate_ats_compatibility(self, resume_content: str) -> int:
        """Validate resume for ATS compatibility and return score."""

        score = 100

        if len(resume_content.split('\n')) < 15:
            score -= 10

        important_keywords = ["analysis", "data", "sql", "python", "experience"]
        keyword_count = sum(1 for kw in important_keywords if kw.lower() in resume_content.lower())

        if keyword_count < 3:
            score -= 15

        number_pattern = r'\b\d+%|\b\d+\s*years?|\b\d+\+|\$\d+'
        achievements = len(re.findall(number_pattern, resume_content))

        if achievements < 3:
            score -= 10

        required_sections = ["PROFESSIONAL SUMMARY", "EXPERIENCE", "SKILLS", "EDUCATION"]
        missing_sections = [s for s in required_sections if s not in resume_content.upper()]

        if missing_sections:
            score -= len(missing_sections) * 5

        return max(score, 60)
