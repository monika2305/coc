"""
GlassBox AI Engine
Provides structured understanding, JD requirement extraction, semantic evidence generation,
personalized question creation, and answer evaluation using Google Gemini / Gemma models.
"""
from ai.llm_service import (
    analyze_job_description,
    analyze_resume,
    is_gemini_configured,
    AIServiceUnavailableError
)
from ai.schemas import (
    JDAnalysisRequest,
    JDAnalysisResponse,
    SkillSubskills,
    ResumeAnalysisRequest,
    ResumeAnalysisResponse,
    ResumeSkillEvidence,
    ResumeExperienceItem,
    ResumeProjectItem
)

__all__ = [
    "analyze_job_description",
    "analyze_resume",
    "is_gemini_configured",
    "AIServiceUnavailableError",
    "JDAnalysisRequest",
    "JDAnalysisResponse",
    "SkillSubskills",
    "ResumeAnalysisRequest",
    "ResumeAnalysisResponse",
    "ResumeSkillEvidence",
    "ResumeExperienceItem",
    "ResumeProjectItem"
]
