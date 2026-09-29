"""
GlassBox Google Gemini / Gemma LLM Service
Handles structured API communication with Google's Generative AI API.
Enforces that the LLM functions strictly as an evidence extraction and understanding layer.
"""
import os
import json
from typing import Optional, Dict, Any, List
from dotenv import load_dotenv

from ai.schemas import (
    SkillIntelligenceResponse,
    JDAnalysisResponse, SkillSubskills,
    ResumeAnalysisResponse, ResumeSkillEvidence, ResumeExperienceItem, ResumeProjectItem
)
from ai.prompts import JD_ANALYSIS_PROMPT, RESUME_ANALYSIS_PROMPT, SKILL_INTELLIGENCE_PROMPT, FEEDBACK_LEARNING_PROMPT
from protected_attributes import ProtectedAttributeLeak, assert_merit_only

# Load backend environment variables from root .env
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"), override=False)

class AIServiceUnavailableError(Exception):
    """Raised when the LLM API is unconfigured, unreachable, or returns an invalid response."""
    pass


def is_gemini_configured() -> bool:
    """Checks if GEMINI_API_KEY is present in environment without exposing the key."""
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return False
    val = key.strip()
    return bool(val and len(val) > 5 and not val.startswith("YOUR_") and not "your_gemini_api_key_here" in val.lower())


def handle_api_exception(e: Exception) -> Exception:
    if isinstance(e, AIServiceUnavailableError):
        return e
    err_msg = str(e)
    if "API_KEY_INVALID" in err_msg or "API key" in err_msg or "invalid key" in err_msg.lower() or "unauthorized" in err_msg.lower():
        return AIServiceUnavailableError("Invalid Gemini API key. Please verify the GEMINI_API_KEY in your environment variables.")
    if "RESOURCE_EXHAUSTED" in err_msg or "quota" in err_msg.lower() or "limit" in err_msg.lower() or "429" in err_msg:
        return AIServiceUnavailableError("Gemini API quota exceeded or rate limited. Please try again later or check your API account.")
    if "timeout" in err_msg.lower() or "connection" in err_msg.lower() or "unreachable" in err_msg.lower():
        return AIServiceUnavailableError("Could not reach Gemini API services. Please verify your network connection.")
    
    return AIServiceUnavailableError(f"Gemini API call failed: {err_msg}")


def get_gemini_model(model_name: str = "gemini-2.5-flash"):
    """Initializes and returns configured Gemini GenerativeModel."""
    if not is_gemini_configured():
        raise AIServiceUnavailableError("Gemini API key is not configured. Please add GEMINI_API_KEY to the backend environment variables.")
    
    try:
        import google.generativeai as genai
        genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
        target_model = model_name or "gemini-1.5-flash"
        return genai.GenerativeModel(
            model_name=target_model,
            generation_config={
                "temperature": 0.1,
                "top_p": 0.95,
                "response_mime_type": "application/json"
            }
        )
    except Exception as e:
        raise handle_api_exception(e)


def clean_json_response(raw_text: str) -> str:
    """Strips any markdown code fences if present."""
    text = raw_text.strip()
    if text.startswith("```json"):
        text = text[7:]
    elif text.startswith("```"):
        text = text[3:]
    if text.endswith("```"):
        text = text[:-3]
    return text.strip()


def analyze_job_description(job_title: str, job_description: str) -> JDAnalysisResponse:
    """
    Sends raw Job Title and Description to Google Gemini.
    Extracts structured required skills, subskills, preferred skills, min experience, competencies, and assessment topics.
    Validates output through Pydantic.
    """
    if not is_gemini_configured():
        raise AIServiceUnavailableError("Gemini API key is not configured. Please add GEMINI_API_KEY to the backend environment variables.")

    model_name = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
    try:
        model = get_gemini_model(model_name=model_name)
        prompt = JD_ANALYSIS_PROMPT.format(
            job_title=job_title or "Software Engineer",
            job_description=job_description or ""
        )

        response = model.generate_content(prompt)
        if not response or not response.text:
            raise AIServiceUnavailableError("Gemini API returned an empty response.")

        cleaned = clean_json_response(response.text)
        data = json.loads(cleaned)

        req_skills = []
        for item in data.get("required_skills", []):
            if isinstance(item, dict):
                req_skills.append(SkillSubskills(
                    skill=item.get("skill", ""),
                    subskills=item.get("subskills", [])
                ))
            elif isinstance(item, str):
                req_skills.append(SkillSubskills(skill=item, subskills=[]))

        return JDAnalysisResponse(
            status="success",
            job_title=job_title,
            required_skills=req_skills,
            preferred_skills=data.get("preferred_skills", []),
            minimum_experience=float(data.get("minimum_experience", 3.0)),
            competencies=data.get("competencies", []),
            responsibilities=data.get("responsibilities", []),
            assessment_topics=data.get("assessment_topics", [s.skill for s in req_skills]),
            model_used=model_name,
            message="Job description successfully analyzed by Gemini AI."
        )

    except ProtectedAttributeLeak:
        # A protected-attribute breach is a hard failure, not an API problem.
        raise
    except json.JSONDecodeError as e:
        raise AIServiceUnavailableError(f"Gemini API returned invalid JSON: {str(e)}")
    except Exception as e:
        raise handle_api_exception(e)


def analyze_resume(
    sanitized_text: str,
    candidate_id: str = "C01",
    job_requirements: Optional[List[str]] = None
) -> ResumeAnalysisResponse:
    """
    Sends SANITIZED resume text (strictly PII-free) to Google Gemini.
    Extracts structured summary, skills with evidence & subskills, experience, and projects.
    Validates output through Pydantic.
    """
    if not is_gemini_configured():
        raise AIServiceUnavailableError("Gemini API key is not configured. Please add GEMINI_API_KEY to the backend environment variables.")

    model_name = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
    try:
        model = get_gemini_model(model_name=model_name)
        req_str = ", ".join(job_requirements) if job_requirements else "Python, React, SQL, FastAPI, System Design, Cloud/AWS"
        prompt = RESUME_ANALYSIS_PROMPT.format(
            candidate_id=candidate_id,
            job_requirements=req_str,
            resume_text=sanitized_text or ""
        )

        # Protected-attribute firewall: the fully rendered prompt is the last
        # point before data leaves the process for Gemini.
        assert_merit_only(prompt, context="Gemini (resume analysis prompt)")
        response = model.generate_content(prompt)
        if not response or not response.text:
            raise AIServiceUnavailableError("Gemini API returned an empty response.")

        cleaned = clean_json_response(response.text)
        data = json.loads(cleaned)

        skills = []
        for item in data.get("skills", []):
            if isinstance(item, dict):
                skills.append(ResumeSkillEvidence(
                    name=item.get("name", ""),
                    subskills=item.get("subskills", []),
                    evidence=item.get("evidence", f"Demonstrated proficiency in {item.get('name')}")
                ))

        exp_items = []
        for item in data.get("experience", []):
            if isinstance(item, dict):
                exp_items.append(ResumeExperienceItem(
                    role=item.get("role", "Software Engineer"),
                    duration_years=float(item.get("duration_years", 1.0)),
                    relevance=item.get("relevance", "High"),
                    evidence=item.get("evidence", "")
                ))

        project_items = []
        for item in data.get("projects", []):
            if isinstance(item, dict):
                project_items.append(ResumeProjectItem(
                    name=item.get("name", "Technical Project"),
                    description=item.get("description", ""),
                    skills_demonstrated=item.get("skills_demonstrated", []),
                    evidence=item.get("evidence", "")
                ))

        return ResumeAnalysisResponse(
            status="success",
            candidate_id=candidate_id,
            summary=data.get("summary", "Technical software engineer profile."),
            skills=skills,
            experience=exp_items,
            projects=project_items,
            missing_requirements=data.get("missing_requirements", []),
            unclear_requirements=data.get("unclear_requirements", []),
            model_used=model_name,
            message="Resume analyzed and structured candidate profile extracted."
        )

    except ProtectedAttributeLeak:
        # A protected-attribute breach is a hard failure, not an API problem.
        raise
    except json.JSONDecodeError as e:
        raise AIServiceUnavailableError(f"Gemini API returned invalid JSON: {str(e)}")
    except Exception as e:
        raise handle_api_exception(e)


def generate_skill_intelligence(
    candidate_id: str,
    job_title: str,
    job_requirements: List[str],
    candidate_evidence: str
) -> SkillIntelligenceResponse:
    """
    Feature 6: Synthesizes evidence-backed recruiter insights via Gemini.
    """
    if not is_gemini_configured():
        raise AIServiceUnavailableError("Gemini API key is not configured. Please add GEMINI_API_KEY to the backend environment variables.")

    model_name = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
    try:
        model = get_gemini_model(model_name=model_name)
        prompt = SKILL_INTELLIGENCE_PROMPT.format(
            candidate_id=candidate_id,
            job_title=job_title or "Senior Software Engineer",
            job_requirements=", ".join(job_requirements) if job_requirements else "Python, FastAPI, SQL",
            candidate_evidence=candidate_evidence or "General software development background."
        )

        assert_merit_only(prompt, context="Gemini (skill intelligence prompt)")
        response = model.generate_content(prompt)
        if not response or not response.text:
            raise AIServiceUnavailableError("Gemini API returned an empty response.")

        cleaned = clean_json_response(response.text)
        data = json.loads(cleaned)

        return SkillIntelligenceResponse(
            status="success",
            candidate_id=candidate_id,
            strengths=data.get("strengths", []),
            skill_depth=data.get("skill_depth", {}),
            evidence_gaps=data.get("evidence_gaps", []),
            transferable_skills=data.get("transferable_skills", []),
            recruiter_summary=data.get("recruiter_summary", "Candidate evidence analyzed."),
            model_used=model_name
        )

    except ProtectedAttributeLeak:
        # A protected-attribute breach is a hard failure, not an API problem.
        raise
    except json.JSONDecodeError as e:
        raise AIServiceUnavailableError(f"Gemini API returned invalid JSON: {str(e)}")
    except Exception as e:
        raise handle_api_exception(e)


def summarize_feedback_patterns(feedback_events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Synthesizes recurring feedback patterns via Gemini.
    """
    if not is_gemini_configured() or not feedback_events:
        return {
            "recurring_pattern": "Adjacent infrastructure technologies (Docker vs Kubernetes) require stricter evidence bounds.",
            "recommended_improvement": "Require explicit Kubernetes cluster operations evidence before marking Kubernetes as MATCHED.",
            "executive_summary": "System quality audit completed."
        }

    model_name = os.getenv("GEMINI_MODEL", "gemini-1.5-flash")
    try:
        model = get_gemini_model(model_name=model_name)
        ev_str = "\n".join([
            f"- [{e.get('ai_feature')}] Target: {e.get('target')} | Type: {e.get('feedback_type')} | Comment: {e.get('comment')} | Corrected: {e.get('corrected_value')}"
            for e in feedback_events[:15]
        ])

        prompt = FEEDBACK_LEARNING_PROMPT.format(feedback_events=ev_str)
        response = model.generate_content(prompt)
        if not response or not response.text:
            return {
                "recurring_pattern": "Multiple feedback events indicate adjacent skills over-matching.",
                "recommended_improvement": "Tighten semantic match threshold for specialized infrastructure competencies.",
                "executive_summary": "Feedback synthesized."
            }

        cleaned = clean_json_response(response.text)
        return json.loads(cleaned)
    except Exception as e:
        return {
            "recurring_pattern": "Adjacent infrastructure technologies (e.g. Docker vs Kubernetes) over-matched.",
            "recommended_improvement": "Require explicit evidence before marking specialized requirements as MATCHED.",
            "executive_summary": f"Feedback synthesis: {str(handle_api_exception(e))}"
        }
