"""
Glass Box API — The Auditable Hiring Decision Layer
FastAPI backend with two-sided architecture:
1. Candidate / Applicant Flow: Resume Ingestion + Role-Specific Technical Assessment
2. HR / Recruiter Flow: Blind Screening + Multi-Source Evidence Ranking + Decision X-Ray + Recruiter Override Auditor

Run: uvicorn api:app --reload --port 8000
Docs: http://localhost:8000/docs
"""

import functools
import json
import sqlite3
import math
import re
import csv
import io
import random
import secrets
import time
from datetime import datetime, timezone
from html import escape as html_escape
from urllib.parse import urlencode
from pathlib import Path
from typing import List, Literal, Optional, Dict, Any
import os
from dotenv import load_dotenv

# Real environment variables (e.g. set by the hosting platform) take precedence;
# .env only fills in values that are not already set.
load_dotenv(override=False)

from fastapi import Depends, FastAPI, HTTPException, Query, Request, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import RedirectResponse, StreamingResponse, JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator

import pymupdf  # Local PDF resume parser
import requests  # Outbound HTTP for the LinkedIn OpenID Connect token + userinfo calls

from engine import (
    Candidate, JobDescription, EvaluationCriteria, OverrideEvent,
    rank_candidates, decision_xray, override_bias_test,
)
from conflict_detector import (
    detect_evidence_conflicts_for_candidate,
    init_evidence_conflicts_table,
    sync_conflicts_to_db,
    get_candidate_conflicts_from_db
)
from assessment_bank import assessment_coverage, generate_assessment_for_jd, public_questions, score_assessment_submission
import resume_stability
from protected_attributes import (
    CandidateProtectedAttributes,
    COMMUNITY_CATEGORIES,
    DISABILITY_STATUSES,
    PROTECTED_FIELDS,
    VERIFICATION_STATUSES,
    assert_merit_only,
    build_ai_candidate_payload,
    resolve_verification_status,
)
from nlp_matcher import compute_detailed_semantic_evidence_matches, get_embedding_model
from ai.llm_service import (
    analyze_job_description as ai_llm_analyze_jd,
    analyze_resume as ai_llm_analyze_resume,
    generate_skill_intelligence as ai_llm_skill_intelligence,
    summarize_feedback_patterns as ai_llm_summarize_feedback,
    is_gemini_configured,
    AIServiceUnavailableError
)
from ai.schemas import SkillIntelligenceRequest, FeedbackSubmissionRequest

# Tenant-scoped data access. Every organization's records live in one database,
# so reads and writes of tenant-owned tables go through this package, which
# requires an organization context and never falls back to a global query.
# Authentication does not exist yet, so handlers act for the single default
# organization and say so by calling default_org_context(); those call sites are
# exactly the ones that will take a real authenticated organization later.
import evidence_sources
import repositories
import resume_files
from repositories import OrgContext, TenantScopeError, default_org_context

# access.py decides what each role may call. security.py covers the time before the
# first account exists, when there is nobody to sign in.
import access
import actors
import demo_mode
import explanation
import limits
import passwords
import fairness
import resume_dates
import security
import sign_in

# Database path configuration
# A postgres:// address uses that server (postgres.py). Anything else is a SQLite file.
db_url_env = (os.getenv("DATABASE_URL") or "").strip()
DATABASE_SERVER = db_url_env if db_url_env.startswith(("postgres://", "postgresql://")) else None
if DATABASE_SERVER:
    import postgres

    DB_PATH = None
elif db_url_env:
    if db_url_env.startswith("sqlite:///"):
        DB_PATH = Path(db_url_env.replace("sqlite:///", ""))
    else:
        DB_PATH = Path(db_url_env)
else:
    DB_PATH = Path(__file__).parent / "clearhire.db"

SAMPLE_DATA_PATH = Path(__file__).parent / "sample_data.json"
SAMPLE_DATA_ML_PATH = Path(__file__).parent / "sample_data_ml.json"

# ---------------------------------------------------------------------------
# Sign In with LinkedIn using OpenID Connect — configuration
#
# NOTE ON WORDING: per LinkedIn's own documentation, "Sign In with LinkedIn
# using OpenID Connect does not verify user identities and should not be
# marketed as such." User-facing copy for this step therefore says
# "LinkedIn Sign-In Confirmed" / "Account Confirmed", never "Verified".
# The linkedin_verifications table and its identity_status values are left
# unchanged for backwards compatibility.
# ---------------------------------------------------------------------------
LINKEDIN_CLIENT_ID = (os.getenv("LINKEDIN_CLIENT_ID") or "").strip()
LINKEDIN_CLIENT_SECRET = (os.getenv("LINKEDIN_CLIENT_SECRET") or "").strip()
LINKEDIN_REDIRECT_URI = (os.getenv("LINKEDIN_REDIRECT_URI") or "http://localhost:8000/auth/linkedin/callback").strip()
FRONTEND_URL = ((os.getenv("FRONTEND_URL") or "http://localhost:5173").strip()).rstrip("/")

LINKEDIN_AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
LINKEDIN_TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
LINKEDIN_USERINFO_URL = "https://api.linkedin.com/v2/userinfo"
LINKEDIN_SCOPE = "openid profile email"
LINKEDIN_STATE_TTL_SECONDS = 600  # unused state tokens expire after 10 minutes


def linkedin_is_configured() -> bool:
    """True only when both halves of the OAuth client credential are present."""
    return bool(LINKEDIN_CLIENT_ID and LINKEDIN_CLIENT_SECRET)


app = FastAPI(
    title="Glass Box API",
    description="The Auditable Hiring Decision Layer (ArchiTechs — Code O'Clock PS5)",
    version="3.0.0",
    dependencies=[Depends(access.build_guard(lambda: get_conn(), lambda: default_org_context()))],
)

allowed_origins_env = os.getenv("ALLOWED_ORIGINS")
if allowed_origins_env:
    origins = [o.strip() for o in allowed_origins_env.split(",") if o.strip()]
else:
    # The local frontend only. Sign-in sends a cookie, which browsers refuse to
    # combine with "*", so other origins must be listed in ALLOWED_ORIGINS.
    origins = ["http://localhost:5173", "http://127.0.0.1:5173"]

# Added before CORS so it runs inside it: a page can then read why it was refused.
app.add_middleware(
    limits.LimitMiddleware,
    sign_in_required=lambda: access.sign_in_required(lambda: get_conn(), lambda: default_org_context()),
    shared_conn=lambda: get_conn() if on_server() else None)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    # Browsers reject credentialed requests against a "*" origin, so only allow
    # credentials when explicit origins are configured via ALLOWED_ORIGINS.
    allow_credentials=origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)
# Every audit event names its actor; see actors.py for what is and is not claimed.
app.add_middleware(
    actors.ActorMiddleware, cookie=sign_in.COOKIE,
    find_user=lambda token: sign_in.find_user(get_conn, default_org_context, token))
app.include_router(sign_in.build_router(lambda: get_conn(), lambda: default_org_context()))


# ---------------------------------------------------------------------------
# SQLite Setup & Schema (Separating Decision Features from Identity/Audit)
# ---------------------------------------------------------------------------

def on_server() -> bool:
    return bool(DATABASE_SERVER) and postgres.chosen(DATABASE_SERVER, DB_PATH)


def get_conn(path=None):
    """The single SQLite connection factory for the whole application.

    Foreign key enforcement is enabled here because in SQLite it is a
    PER-CONNECTION setting, not a property of the database file: a pragma set
    once at startup would protect only that one connection and silently leave
    every later request unenforced. Every connection the application opens comes
    from this function, so enabling it here is what makes enforcement actually
    reliable rather than nominal.

    The schema's declared relationships are all ON DELETE NO ACTION, so deleting
    a row that still has children fails loudly instead of orphaning it. The
    identity migration suspends enforcement for the duration of a table rebuild
    and verifies integrity before committing -- see
    repositories.identity_migration.
    """
    if path is None and on_server():
        return postgres.connect(DATABASE_SERVER)
    conn = sqlite3.connect(path or DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    # Overwrite whatever is deleted or replaced, so an erased application cannot be
    # read back out of the file (repositories/erasure.py).
    conn.execute("PRAGMA secure_delete = ON")
    return conn


def init_db():
    if on_server():
        # The tables are defined once, below. Build them empty in memory and copy them.
        template = get_conn(":memory:")
        _create_tables(template)
        postgres.apply_schema(DATABASE_SERVER, template)
        template.close()
        return
    conn = get_conn()
    _create_tables(conn)
    conn.close()


def _create_tables(conn):
    cursor = conn.cursor()

    # 1. Decision Features (Consumed by Multi-Source Ranker)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidate_core (
            id TEXT PRIMARY KEY,
            skills TEXT,
            years_experience REAL,
            evidence_snippets TEXT,
            assessment_score REAL DEFAULT 0.85,
            assessment_skill_evidence TEXT DEFAULT '{}',
            parsing_integrity_status TEXT DEFAULT 'OK',
            parsing_integrity_reasons TEXT DEFAULT '[]'
        )
    """)

    # 2. Identity / Audit-Only Attributes (Isolated; strictly excluded from Ranking)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidate_audit (
            candidate_id TEXT PRIMARY KEY,
            name TEXT,
            email TEXT,
            phone TEXT,
            location TEXT,
            college TEXT,
            college_tier TEXT,
            employment_gap_months INTEGER,
            zip_code TEXT,
            identity_revealed INTEGER DEFAULT 0,
            FOREIGN KEY (candidate_id) REFERENCES candidate_core(id)
        )
    """)

    # 3. Job Descriptions
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS job_descriptions (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            title TEXT,
            required_skills TEXT,
            min_experience REAL
        )
    """)

    # 4. Evaluation Criteria (Configurable & Lockable before screening)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS evaluation_criteria (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            weight_resume REAL DEFAULT 0.50,
            weight_assessment REAL DEFAULT 0.30,
            weight_experience REAL DEFAULT 0.20,
            is_locked INTEGER DEFAULT 1
        )
    """)

    # 5. Assessment Submissions (Candidate responses & traceable results)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS assessment_submissions (
            candidate_id TEXT PRIMARY KEY,
            answers TEXT,
            overall_score REAL,
            skill_scores TEXT,
            breakdown TEXT,
            submitted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 6. Candidate Decision Timeline
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidate_timeline (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT,
            step_name TEXT,
            status TEXT,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 7. Recruiter Override Events & Decision Divergence Audit Log
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS override_events (
            row_id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT,
            job_id TEXT DEFAULT 'job_001',
            ai_rank INTEGER,
            ai_recommended INTEGER,
            recruiter_decision INTEGER,
            proxy_group TEXT,
            reason TEXT DEFAULT '',
            revealed_at_decision INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 8. Job Openings Entity

    # 15. Candidate Selection Table (Persistent Human Recruiter Selection & Final Decision)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidate_selection (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT NOT NULL,
            candidate_id TEXT NOT NULL,
            status TEXT DEFAULT 'SELECTED',
            selected_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            selected_by TEXT,
            identity_revealed_at TIMESTAMP,
            final_decision TEXT,
            final_decision_at TIMESTAMP,
            UNIQUE(job_id, candidate_id)
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS job_openings (
            id TEXT PRIMARY KEY,
            job_code TEXT UNIQUE,
            title TEXT,
            description TEXT,
            required_skills TEXT,
            preferred_skills TEXT DEFAULT '[]',
            min_experience REAL DEFAULT 3.0,
            status TEXT DEFAULT 'Open',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 9. AI Job Requirements
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS job_requirements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            job_id TEXT,
            requirement TEXT,
            category TEXT DEFAULT 'technical',
            priority TEXT DEFAULT 'required',
            source TEXT DEFAULT 'AI Extraction',
            ai_confidence TEXT DEFAULT 'High'
        )
    """)

    # 10. AI Resume Evidence
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS resume_evidence (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT,
            job_id TEXT,
            requirement TEXT,
            evidence_text TEXT,
            semantic_score REAL,
            confidence TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 11. AI Role Assessment Questions Bank
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS assessment_questions (
            id TEXT PRIMARY KEY,
            job_id TEXT,
            requirement TEXT,
            competency TEXT,
            question TEXT,
            options TEXT,
            correct_index INTEGER,
            explanation TEXT,
            approved INTEGER DEFAULT 1
        )
    """)

    # 12. Assessment Results
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS assessment_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT,
            job_id TEXT,
            question_id TEXT,
            score REAL,
            evidence TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 13. AI Analysis Logs
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ai_analysis_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT,
            job_id TEXT,
            analysis_type TEXT,
            model TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            status TEXT
        )
    """)

    # 14. AI Re-Analysis Audit Log
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ai_reanalysis_audit (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT,
            job_id TEXT,
            previous_score REAL,
            new_score REAL,
            score_delta REAL,
            previous_skills TEXT,
            new_skills TEXT,
            added_skills TEXT,
            missing_requirements TEXT,
            material_changes TEXT,
            model_used TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)

    # 15. AI Feedback & Learning Store
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS ai_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT,
            job_id TEXT DEFAULT 'job_001',
            feedback_type TEXT,
            ai_feature TEXT,
            target TEXT,
            rating INTEGER DEFAULT 5,
            comment TEXT,
            corrected_value TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'LOGGED',
            bias_flag_reason TEXT DEFAULT ''
        )
    """)

    # 16. Consent-Based Post-Shortlist Verification Request Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS verification_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT NOT NULL,
            job_id TEXT NOT NULL,
            status TEXT DEFAULT 'Not Requested',
            requested_at TIMESTAMP,
            consent_status TEXT DEFAULT 'Not Requested',
            consent_timestamp TIMESTAMP,
            completed_at TIMESTAMP,
            UNIQUE(candidate_id, job_id)
        )
    """)

    # 17. LinkedIn Verifications Table (OAuth Mock)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS linkedin_verifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            verification_request_id INTEGER,
            candidate_id TEXT NOT NULL,
            provider TEXT DEFAULT 'LinkedIn',
            identity_status TEXT DEFAULT 'Unconfirmed',
            name TEXT,
            email TEXT,
            verified_at TIMESTAMP,
            FOREIGN KEY (verification_request_id) REFERENCES verification_requests(id)
        )
    """)

    # 17b. LinkedIn OAuth State Tokens (CSRF protection, short-lived)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS linkedin_oauth_states (
            state TEXT PRIMARY KEY,
            verification_request_id INTEGER NOT NULL,
            created_at REAL NOT NULL,
            expires_at REAL NOT NULL,
            used INTEGER DEFAULT 0,
            FOREIGN KEY (verification_request_id) REFERENCES verification_requests(id)
        )
    """)

    # 17c. Protected Attributes (candidate-declared community / disability).
    # Deliberately a SEPARATE table from candidate_core: nothing in the merit
    # pipeline joins it, so these values cannot reach AI, matching, scoring or
    # ranking. Populated only from what a candidate declares.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidate_protected_attributes (
            candidate_id TEXT PRIMARY KEY,
            community_category TEXT,
            community_certificate_ref TEXT,
            disability_status TEXT,
            disability_category TEXT,
            disability_percentage REAL,
            udid_certificate_ref TEXT,
            accommodation_request TEXT,
            consent_given INTEGER DEFAULT 0,
            verification_status TEXT DEFAULT 'Not provided',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (candidate_id) REFERENCES candidate_core(id)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_protected_community
        ON candidate_protected_attributes (community_category)
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_protected_disability
        ON candidate_protected_attributes (disability_status)
    """)

    # 17d. Resume Stability Audit (presentation-perturbation audit).
    # Separate from candidate_core: an audit never writes to a candidate's
    # production record. Full resume texts are deliberately not stored here.
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS resume_stability_runs (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            candidate_id TEXT NOT NULL,
            job_id TEXT,
            baseline_score REAL,
            baseline_rank INTEGER,
            perturbation_count INTEGER,
            max_score_delta REAL,
            max_rank_delta INTEGER,
            state_flip_count INTEGER,
            verdict TEXT,
            pipeline_identity TEXT,
            model_identity TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (candidate_id) REFERENCES candidate_core(id)
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS resume_stability_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id INTEGER NOT NULL,
            perturbation_type TEXT,
            label TEXT,
            score REAL,
            score_delta REAL,
            skill_component_delta REAL,
            assessment_component_delta REAL,
            experience_component_delta REAL,
            rank INTEGER,
            rank_delta INTEGER,
            state_flip_count INTEGER,
            evidence_diff TEXT,
            skills_added TEXT,
            skills_removed TEXT,
            years_experience_delta REAL,
            content_preserved INTEGER,
            text_changed INTEGER,
            error TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (run_id) REFERENCES resume_stability_runs(run_id)
        )
    """)
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_stability_runs_candidate
        ON resume_stability_runs (candidate_id)
    """)

    # 18. Supporting Documents Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS supporting_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            verification_request_id INTEGER,
            candidate_id TEXT NOT NULL,
            document_type TEXT,
            filename TEXT,
            uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'Uploaded',
            FOREIGN KEY (verification_request_id) REFERENCES verification_requests(id)
        )
    """)

    # 19. Verification Audit Events
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS verification_audit_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            verification_request_id INTEGER,
            event_type TEXT,
            actor TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            metadata TEXT,
            FOREIGN KEY (verification_request_id) REFERENCES verification_requests(id)
        )
    """)



    # Schema Migrations
    for col_def in [
        ("candidate_core", "job_id TEXT DEFAULT 'job_001'"),
        ("candidate_core", "evidence_snippets TEXT DEFAULT '[]'"),
        ("candidate_core", "evidence_sources TEXT DEFAULT '{}'"),
        ("candidate_core", "assessment_score REAL DEFAULT 0.85"),
        ("candidate_core", "assessment_skill_evidence TEXT DEFAULT '{}'"),
        ("candidate_core", "raw_resume_text TEXT DEFAULT ''"),
        ("candidate_core", "parsing_integrity_status TEXT DEFAULT 'OK'"),
        ("candidate_core", "parsing_integrity_reasons TEXT DEFAULT '[]'"),
        ("candidate_audit", "job_id TEXT DEFAULT 'job_001'"),
        ("candidate_audit", "name TEXT DEFAULT ''"),
        ("candidate_audit", "email TEXT DEFAULT ''"),
        ("candidate_audit", "phone TEXT DEFAULT ''"),
        ("candidate_audit", "location TEXT DEFAULT ''"),
        ("candidate_audit", "identity_revealed INTEGER DEFAULT 0"),
        ("linkedin_verifications", "linkedin_sub TEXT DEFAULT ''"),
        ("linkedin_verifications", "picture_url TEXT DEFAULT ''"),
        ("linkedin_verifications", "auth_method TEXT DEFAULT 'mock'"),
        ("override_events", "job_id TEXT DEFAULT 'job_001'"),
        ("override_events", "reason TEXT DEFAULT ''"),
        ("override_events", "revealed_at_decision INTEGER DEFAULT 0"),
        ("override_events", "close_call INTEGER NOT NULL DEFAULT 0"),
        ("override_events", "withdrawn INTEGER NOT NULL DEFAULT 0"),
        ("assessment_submissions", "job_id TEXT DEFAULT 'job_001'"),
        ("candidate_timeline", "job_id TEXT DEFAULT 'job_001'"),
    ]:
        try:
            cursor.execute(f"ALTER TABLE {col_def[0]} ADD COLUMN {col_def[1]}")
        except sqlite3.OperationalError:
            pass

    # evidence_conflicts is defined by the conflict detector and used to be
    # created lazily on first use. It is created here instead so the tenancy
    # migration below can give it an organization_id like every other
    # tenant-owned table, rather than it appearing later without one.
    init_evidence_conflicts_table(conn)

    # Tenancy: organizations table, the single default organization,
    # organization_id on every tenant-owned root table, and the backfill.
    # Idempotent and non-destructive, so it is safe on every start.
    repositories.apply_tenancy_schema(cursor)

    # Identity: make SQLite's own primary keys and unique constraints
    # tenant-aware, so a candidate id or job id only has to be unique inside one
    # organization. Rebuilds tables where SQLite cannot alter a key in place;
    # guarded, so an already-migrated database is left alone.
    repositories.apply_identity_migration(cursor)

    # Identity storage for the authentication phases: users, organization
    # memberships and server-side sessions. Schema only -- no user, membership or
    # session row is created here, and nothing in the request path consults these
    # tables yet. Runs after the tenancy schema because two of them reference
    # organizations.
    repositories.apply_identity_schema(cursor)

    # Append-only, hash-chained audit ledger, and the timeline's actor column.
    repositories.apply_ledger_schema(cursor)

    # Requests counted across copies of the server. Belongs to no organization.
    limits.apply_schema(cursor)

    # Private application links. After the identity migration, which gives
    # candidate_core the key these refer to.
    repositories.apply_applicant_schema(cursor)
    repositories.apply_decide_first_schema(cursor)

    # Ensure evaluation criteria row exists
    cursor.execute("INSERT OR IGNORE INTO evaluation_criteria (id, weight_resume, weight_assessment, weight_experience, is_locked) VALUES (1, 0.50, 0.30, 0.20, 1)")

    conn.commit()


init_db()


# ---------------------------------------------------------------------------
# LOCAL AI ENGINE (SentenceTransformers + NLP + Semantic Evidence)
# ---------------------------------------------------------------------------

_ST_MODEL = None
_MODEL_LOAD_FAILED = False

def get_sentence_transformer():
    """Lazy-loads local SentenceTransformer model with fallback."""
    global _ST_MODEL, _MODEL_LOAD_FAILED
    if _ST_MODEL is not None:
        return _ST_MODEL
    if _MODEL_LOAD_FAILED:
        return None
    try:
        from sentence_transformers import SentenceTransformer
        import os
        os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
        _ST_MODEL = SentenceTransformer("all-MiniLM-L6-v2")
        return _ST_MODEL
    except Exception as e:
        print(f"[GlassBox AI] SentenceTransformer initialization note: {e}. Using deterministic NLP fallback.")
        _MODEL_LOAD_FAILED = True
        return None

def compute_cosine_similarity(vec1, vec2) -> float:
    import numpy as np
    dot = np.dot(vec1, vec2)
    norm1 = np.linalg.norm(vec1)
    norm2 = np.linalg.norm(vec2)
    if norm1 == 0 or norm2 == 0:
        return 0.0
    return float(dot / (norm1 * norm2))

COMMON_SKILLS_TAXONOMY = {
    "python": ["python", "fastapi", "django", "flask", "pydantic", "pandas", "numpy"],
    "react": ["react", "react.js", "next.js", "redux", "javascript", "typescript", "tailwind", "css"],
    "sql": ["sql", "postgresql", "mysql", "sqlite", "relational database", "queries", "indexing"],
    "fastapi": ["fastapi", "uvicorn", "asyncio", "restful api", "rest api", "pydantic"],
    "aws": ["aws", "cloud", "s3", "ec2", "lambda", "ecs", "cloudformation", "iam"],
    "docker": ["docker", "containerization", "containers", "docker-compose"],
    "kubernetes": ["kubernetes", "k8s", "helm", "orchestration"],
    "system design": ["system design", "distributed systems", "microservices", "scalability", "architecture", "high-volume"],
    "machine learning": ["machine learning", "ml", "ai", "deep learning", "nlp", "pytorch", "scikit-learn", "tensorflow"],
    "communication": ["communication", "collaboration", "cross-functional", "team player", "leadership", "stakeholder"]
}

TECHNICAL_COMPETENCY_MAP = {
    "Backend Development": ["python", "fastapi", "django", "node.js", "java", "golang", "rest api", "microservices"],
    "Frontend Engineering": ["react", "typescript", "javascript", "html", "css", "vue", "next.js", "ui/ux"],
    "Database & Data Storage": ["sql", "postgresql", "mongodb", "redis", "elasticsearch", "data modeling"],
    "Cloud & Infrastructure": ["aws", "azure", "gcp", "docker", "kubernetes", "ci/cd", "terraform"],
    "Distributed Systems & Scalability": ["system design", "scalability", "distributed", "load balancing", "caching", "high-availability"],
    "AI & Data Science": ["machine learning", "deep learning", "nlp", "pytorch", "scikit-learn", "data analysis"]
}

def isolate_pii(text: str):
    email_match = re.search(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+', text)
    email = email_match.group(0) if email_match else ""
    phone_match = re.search(r'(?:\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}', text)
    phone = phone_match.group(0) if phone_match else ""
    loc_match = re.search(r'\b(?:San Francisco|New York|Austin|Seattle|Boston|Chicago|Denver|London|Toronto|Berlin|Bangalore|Detroit|Dallas|Houston|Atlanta|Los Angeles|Remote)\b(?:,\s*[A-Z]{2})?', text, re.IGNORECASE)
    location = loc_match.group(0) if loc_match else ""
    
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    name = "Candidate"
    if lines:
        first_line = lines[0]
        if len(first_line.split()) in [2, 3] and not any(c in first_line.lower() for c in ["@", "http", ".com", "resume", "cv", "skills", "experience", "summary", "profile"]):
            name = first_line

    identity_record = {
        "name": name,
        "email": email,
        "phone": phone,
        "location": location,
        "is_masked": True
    }
    
    sanitized_text = text
    if email_match:
        sanitized_text = sanitized_text.replace(email, "[EMAIL_MASKED]")
    if phone_match:
        sanitized_text = sanitized_text.replace(phone, "[PHONE_MASKED]")
    if loc_match:
        sanitized_text = re.sub(re.escape(location), "[LOCATION_MASKED]", sanitized_text, flags=re.IGNORECASE)
    if name != "Candidate":
        sanitized_text = re.sub(r'\b' + re.escape(name) + r'\b', "[CANDIDATE_NAME_MASKED]", sanitized_text, flags=re.IGNORECASE)
    
    # Mask URLs, LinkedIn, GitHub handles
    sanitized_text = re.sub(r'https?://\S+', '[URL_MASKED]', sanitized_text)
    sanitized_text = re.sub(r'(?:linkedin\.com/in/|github\.com/)[a-zA-Z0-9_-]+', '[PROFILE_URL_MASKED]', sanitized_text)
    
    # Mask University and College names thoroughly
    sanitized_text = re.sub(
        r'\b(?:University of [A-Za-z]+(?:,\s*[A-Za-z]+)?|[A-Za-z]+ State University|[A-Za-z]+ Institute of Technology|[A-Za-z]+ College|[A-Za-z]+ University|MIT|Stanford|Harvard|Berkeley|Caltech|CMU|Oxford|Cambridge)\b',
        '[COLLEGE_MASKED]',
        sanitized_text,
        flags=re.IGNORECASE
    )
    
    # Mask ZIP codes and demographic tiers
    sanitized_text = re.sub(r'\b(?:zip_)?\d{5}(?:-\d{4})?\b', '[ZIP_MASKED]', sanitized_text, flags=re.IGNORECASE)
    sanitized_text = re.sub(r'\btier\s*\d+\b', '[TIER_MASKED]', sanitized_text, flags=re.IGNORECASE)
    
    return identity_record, sanitized_text

def ai_analyze_resume_text(text: str) -> Dict[str, Any]:
    text_lower = text.lower()
    extracted_skills = []
    sentences = [s.strip() for s in re.split(r'[.\n\r]+', text) if len(s.strip()) > 10]
    
    for canon_skill, keywords in COMMON_SKILLS_TAXONOMY.items():
        for kw in keywords:
            if re.search(r'\b' + re.escape(kw) + r'\b', text_lower):
                matching_sentences = [s for s in sentences if re.search(r'\b' + re.escape(kw) + r'\b', s, re.IGNORECASE)]
                evidence = matching_sentences[0] if matching_sentences else f"'{kw}' is listed, with no supporting sentence."
                display_name = canon_skill.title() if canon_skill not in ["sql", "aws", "ml", "ai"] else canon_skill.upper()
                if display_name == "System Design": display_name = "System Design"
                if display_name == "Fastapi": display_name = "FastAPI"
                if display_name == "Machine Learning": display_name = "Machine Learning"
                
                if not any(s["name"] == display_name for s in extracted_skills):
                    strength = 0.92 if len(matching_sentences) >= 2 else 0.80
                    confidence = "High" if strength >= 0.85 else "Medium"
                    extracted_skills.append({
                        "name": display_name,
                        "evidence": evidence.strip(),
                        "strength": strength,
                        "confidence": confidence
                    })
                break
                
    # Zero when the resume does not say; this used to invent 5 years.
    experience_years = resume_dates.stated_years(text)
    if experience_years is None:
        experience_years = resume_dates.years_from_dates(text) or 0.0

    projects = []
    proj_headers = [s for s in sentences if any(k in s.lower() for k in ["designed", "built", "implemented", "architected", "developed", "deployed"])]
    for p in proj_headers[:4]:
        projects.append({
            "summary": p.strip(),
            "confidence": "High"
        })

    competencies = []
    for comp_name, comp_keywords in TECHNICAL_COMPETENCY_MAP.items():
        matches = [kw for kw in comp_keywords if re.search(r'\b' + re.escape(kw) + r'\b', text_lower)]
        if matches:
            competencies.append({
                "competency": comp_name,
                "evidence_strength": "Strong" if len(matches) >= 2 else "Moderate",
                "matched_terms": matches[:3]
            })

    return {
        "skills": extracted_skills,
        "experience_years": round(experience_years, 1),
        "projects": projects,
        "competencies": competencies,
        "education": "Not extracted",
        "raw_character_count": len(text)
    }

# Embedding memo for compute_semantic_match().
#
# rank() calls compute_semantic_match() once per candidate per requirement, and
# each call used to re-encode both the requirement AND that candidate's entire
# evidence corpus -- ~160 full encodes per /rank request for 20 candidates x 8
# requirements, repeated identically on every page load (10-20s each).
#
# model.encode() is deterministic, so identical inputs are served from memory.
# Keys use the exact same argument shape the original calls used (a single
# string, or the full sentence list as a tuple), so the cached arrays are the
# same arrays the uncached path would produce and scores are unchanged.
_ST_EMBED_CACHE: Dict[Any, Any] = {}
_ST_EMBED_CACHE_MAX = 4096


def _cached_st_encode(st_model, texts):
    key = texts if isinstance(texts, str) else ("__list__",) + tuple(texts)
    hit = _ST_EMBED_CACHE.get(key)
    if hit is None:
        if len(_ST_EMBED_CACHE) >= _ST_EMBED_CACHE_MAX:
            _ST_EMBED_CACHE.clear()
        hit = st_model.encode(texts)
        _ST_EMBED_CACHE[key] = hit
    return hit


def compute_semantic_match(requirement: str, resume_sentences: List[str], st_model = None):
    import math, numpy as np
    if not resume_sentences:
        return (0.45, "No direct project context detected in resume.", "Low")

    if st_model is not None:
        try:
            req_emb = _cached_st_encode(st_model, requirement)
            sent_embs = _cached_st_encode(st_model, resume_sentences)
            sims = [compute_cosine_similarity(req_emb, s_emb) for s_emb in sent_embs]
            best_idx = int(np.argmax(sims))
            raw_sim = sims[best_idx]
            normalized_score = min(0.98, max(0.40, 0.40 + (raw_sim * 0.70)))
            best_evidence = resume_sentences[best_idx]
            confidence = "High" if normalized_score >= 0.75 else "Medium" if normalized_score >= 0.55 else "Low"
            return (round(float(normalized_score), 3), best_evidence, confidence)
        except Exception as e:
            print(f"[GlassBox AI] Semantic embedding calculation fallback: {e}")

    req_tokens = set(re.findall(r'\w+', requirement.lower()))
    best_overlap = 0.0
    best_sent = resume_sentences[0]
    for s in resume_sentences:
        s_tokens = set(re.findall(r'\w+', s.lower()))
        if not s_tokens: continue
        overlap = len(req_tokens.intersection(s_tokens)) / max(1, math.sqrt(len(req_tokens) * len(s_tokens)))
        if overlap > best_overlap:
            best_overlap = overlap
            best_sent = s
    sim_score = min(0.95, max(0.40, 0.45 + (best_overlap * 0.50)))
    confidence = "High" if sim_score >= 0.75 else "Medium" if sim_score >= 0.55 else "Low"
    return (round(sim_score, 3), best_sent, confidence)

def match_candidate_against_job(candidate_qualifications: Dict[str, Any], job_requirements: List[str], min_experience: float):
    model = get_sentence_transformer()
    evidence_corpus = []
    for sk in candidate_qualifications.get("skills", []):
        evidence_corpus.append(f"{sk['name']}: {sk.get('evidence', '')}")
    for proj in candidate_qualifications.get("projects", []):
        evidence_corpus.append(proj.get("summary", ""))
        
    if not evidence_corpus:
        evidence_corpus = ["General software development and technical project implementation."]

    semantic_evidence_items = []
    total_semantic_score = 0.0
    
    for req in job_requirements:
        score, snippet, conf = compute_semantic_match(req, evidence_corpus, model)
        total_semantic_score += score
        semantic_evidence_items.append({
            "requirement": req,
            "semantic_score": score,
            "relevance_percent": int(round(score * 100)),
            "evidence_text": snippet,
            "confidence": conf,
            "strength": "Strong Evidence" if score >= 0.80 else "Moderate Evidence" if score >= 0.60 else "Partial Evidence"
        })

    avg_skill_evidence_score = total_semantic_score / max(1, len(job_requirements))
    cand_exp = candidate_qualifications.get("experience_years", 0.0)
    exp_ratio = min(1.0, cand_exp / max(1.0, min_experience))
    experience_score = round(exp_ratio, 3)

    return {
        "skill_evidence_score": round(avg_skill_evidence_score, 3),
        "experience_score": experience_score,
        "candidate_experience_years": cand_exp,
        "required_experience_years": min_experience,
        "semantic_evidence": semantic_evidence_items,
        "ai_model_used": "SentenceTransformer all-MiniLM-L6-v2 (Local Offline Embeddings)" if model else "Local Deterministic NLP Tokenizer Engine",
        "overall_confidence": "High" if avg_skill_evidence_score >= 0.75 else "Medium"
    }


# ---------------------------------------------------------------------------
# Database Helpers
# ---------------------------------------------------------------------------

def log_timeline_event(candidate_id: str, step_name: str, status: str, description: str,
                       ctx: Optional[OrgContext] = None):
    """Append a timeline event. The organization is explicit; there is no global default inside the repository."""
    try:
        conn = get_conn()
        repositories.timeline.log_event(conn, ctx or default_org_context(),
                                        candidate_id, step_name, status, description)
        conn.commit()
        conn.close()
    except Exception as e:
        print("Timeline logging error:", e)


def load_evaluation_criteria() -> EvaluationCriteria:
    conn = get_conn()
    row = conn.execute("SELECT * FROM evaluation_criteria WHERE id = 1").fetchone()
    conn.close()
    if not row:
        return EvaluationCriteria()
    return EvaluationCriteria(
        weight_resume=float(row["weight_resume"]),
        weight_assessment=float(row["weight_assessment"]),
        weight_experience=float(row["weight_experience"]),
        is_locked=bool(row["is_locked"])
    )


def load_candidates_from_db(job_id: Optional[str] = None,
                            ctx: Optional[OrgContext] = None) -> List[Candidate]:
    """Load candidates for scoring, for one organization.

    With job_id, only that role's applicants are returned (matched by the job's id
    or job_code, since both forms have been stored historically). Without it, all
    of the organization's candidates are returned, as before.

    The organization filter is unconditional: there is no argument combination
    that loads candidates across organizations into a ranking. Scoring itself is
    untouched -- this only decides which rows are eligible to be scored.
    """
    conn = get_conn()
    ctx = ctx or default_org_context()
    org_id = repositories.require_org(ctx)
    cursor = conn.cursor()
    query = """
        SELECT
            c.id, c.skills, c.years_experience, c.evidence_snippets,
            c.assessment_score, c.assessment_skill_evidence,
            a.name, a.email, a.phone, a.location, a.college, a.college_tier,
            a.employment_gap_months, a.zip_code, a.identity_revealed
        FROM candidate_core c
        LEFT JOIN candidate_audit a
               ON c.id = a.candidate_id AND a.organization_id = c.organization_id
        WHERE c.organization_id = ?
    """
    params: tuple = (org_id,)
    if job_id:
        job_row = repositories.jobs.get_job(conn, ctx, job_id)
        keys = {job_id} | ({job_row["id"], job_row["job_code"]} if job_row else set())
        keys.discard(None)
        query += " AND c.job_id IN (%s)" % ",".join("?" for _ in keys)
        params = (org_id,) + tuple(sorted(keys))
    rows = cursor.execute(query, params).fetchall()
    conn.close()

    candidates = []
    for r in rows:
        skills = json.loads(r["skills"]) if r["skills"] else []
        skill_evidence = json.loads(r["assessment_skill_evidence"]) if r["assessment_skill_evidence"] else {}
        candidates.append(Candidate(
            id=r["id"],
            name=r["name"] or f"Candidate {r['id']}",
            skills=skills,
            years_experience=float(r["years_experience"] or 0.0),
            assessment_score=float(r["assessment_score"] if r["assessment_score"] is not None else 0.0),
            assessment_skill_evidence=skill_evidence,
            college=r["college"] or "Unknown College",
            college_tier=r["college_tier"] or "tier2",
            employment_gap_months=int(r["employment_gap_months"] or 0),
            zip_code=r["zip_code"] or "zip_00000",
        ))
    return candidates


def load_candidate_records_dict(ctx: Optional[OrgContext] = None) -> Dict[str, Dict[str, Any]]:
    """Candidate display/evidence records for one organization, keyed by candidate id."""
    conn = get_conn()
    ctx = ctx or default_org_context()
    org_id = repositories.require_org(ctx)
    cursor = conn.cursor()
    rows = cursor.execute("""
        SELECT
            c.id, c.skills, c.years_experience, c.evidence_snippets,
            c.assessment_score, c.assessment_skill_evidence,
            c.parsing_integrity_status, c.parsing_integrity_reasons,
            a.name, a.email, a.phone, a.location, a.college, a.college_tier,
            a.employment_gap_months, a.zip_code, a.identity_revealed
        FROM candidate_core c
        LEFT JOIN candidate_audit a
               ON c.id = a.candidate_id AND a.organization_id = c.organization_id
        WHERE c.organization_id = ?
    """, (org_id,)).fetchall()
    conn.close()

    records = {}
    for r in rows:
        records[r["id"]] = {
            "id": r["id"],
            "skills": json.loads(r["skills"]) if r["skills"] else [],
            "years_experience": float(r["years_experience"] or 0.0),
            "evidence_snippets": json.loads(r["evidence_snippets"]) if r["evidence_snippets"] else [],
            "assessment_score": float(r["assessment_score"] if r["assessment_score"] is not None else 0.0),
            "assessment_skill_evidence": json.loads(r["assessment_skill_evidence"]) if r["assessment_skill_evidence"] else {},
            # Input-quality annotation. Exposed for display only; never read by the scorer.
            "parsing_integrity_status": r["parsing_integrity_status"] or "OK",
            "parsing_integrity_reasons": json.loads(r["parsing_integrity_reasons"]) if r["parsing_integrity_reasons"] else [],
            "identity": {
                "name": r["name"] or f"Candidate {r['id']}",
                "email": r["email"] or "",
                "phone": r["phone"] or "",
                "location": r["location"] or "Unknown Location",
                "college": r["college"] or "Not stated",
                "college_tier": r["college_tier"] or "tier2",
                "employment_gap_months": int(r["employment_gap_months"] or 0),
                "zip_code": r["zip_code"] or "zip_00000",
                "identity_revealed": bool(r["identity_revealed"]),
            }
        }
    return records


def load_jd_from_db(ctx: Optional[OrgContext] = None) -> Optional[JobDescription]:
    conn = get_conn()
    row = repositories.jobs.get_active_job_description(conn, ctx or default_org_context())
    conn.close()
    if not row:
        return None
    return JobDescription(
        title=row["title"] or "Software Engineer",
        required_skills=json.loads(row["required_skills"]),
        min_experience=float(row["min_experience"]),
    )


def find_job_row(conn, job_ref, ctx: Optional[OrgContext] = None):
    """Look up a job opening by id or job_code, scoped to one organization.

    Every endpoint that resolves a client-supplied job reference goes through
    here, so a job belonging to another organization is simply not found. Until
    sign-in exists the organization is the default one.
    """
    return repositories.jobs.get_job(conn, ctx or default_org_context(), job_ref)


def load_jd_for_job(job_ref: Optional[str],
                    ctx: Optional[OrgContext] = None) -> Optional[JobDescription]:
    """The JobDescription for one opening (by id or job_code); falls back to the global JD."""
    if job_ref:
        conn = get_conn()
        row = repositories.jobs.get_job(conn, ctx or default_org_context(), job_ref)
        conn.close()
        if row:
            return JobDescription(
                title=row["title"],
                required_skills=json.loads(row["required_skills"]) if row["required_skills"] else [],
                min_experience=float(row["min_experience"]),
            )
    return load_jd_from_db()


def load_jd_for_candidate(candidate_id: str,
                          ctx: Optional[OrgContext] = None) -> Optional[JobDescription]:
    """The JobDescription for the role this candidate applied to."""
    ctx = ctx or default_org_context()
    conn = get_conn()
    row = repositories.candidates.get_candidate(conn, ctx, candidate_id)
    conn.close()
    return load_jd_for_job(row["job_id"] if row else None, ctx)


def candidate_job_id(candidate_id: str, ctx: Optional[OrgContext] = None) -> Optional[str]:
    ctx = ctx or default_org_context()
    conn = get_conn()
    row = repositories.candidates.get_candidate(conn, ctx, candidate_id)
    conn.close()
    return row["job_id"] if row else None


# ---------------------------------------------------------------------------
# Pydantic Request/Response Models
# ---------------------------------------------------------------------------

class CandidateIn(BaseModel):
    id: str
    name: str
    email: Optional[str] = ""
    phone: Optional[str] = ""
    location: Optional[str] = ""
    skills: List[str]
    years_experience: float
    evidence_snippets: Optional[List[str]] = []
    assessment_score: Optional[float] = 0.0
    assessment_skill_evidence: Optional[Dict[str, float]] = {}
    college: str = "Not stated"
    college_tier: str = "unknown"
    employment_gap_months: int = 0
    zip_code: str = "unknown"


class CandidateApplyIn(BaseModel):
    name: str
    email: str
    phone: Optional[str] = ""
    location: Optional[str] = ""
    resume_text: Optional[str] = ""
    college: Optional[str] = "Not stated"
    college_tier: Optional[str] = "unknown"
    employment_gap_months: Optional[int] = 0


class AssessmentSubmitIn(BaseModel):
    candidate_id: str
    answers: Dict[str, int] # question_id -> chosen option index


class CriteriaIn(BaseModel):
    """Proposed scoring weights.

    Validated here because these three numbers *are* the scoring formula. The
    engine divides by their sum, so a set that does not add up to 1.0 still
    produces scores in range -- but it stops the stored row reading as the
    percentages the product reports everywhere ("50/30/20"), and a negative or
    all-zero set is genuinely destructive: a negative weight inverts the meaning
    of a component, and an all-zero set collapses every candidate to 0.0 and
    destroys ranking entirely.
    """

    weight_resume: float = 0.50
    weight_assessment: float = 0.30
    weight_experience: float = 0.20
    is_locked: bool = True

    @field_validator("weight_resume", "weight_assessment", "weight_experience")
    @classmethod
    def _within_unit_interval(cls, value: float, info) -> float:
        if not math.isfinite(value):
            raise ValueError("%s must be a finite number." % info.field_name)
        if value < 0.0 or value > 1.0:
            raise ValueError(
                "%s must be between 0.0 and 1.0; a negative weight would invert "
                "the meaning of that evidence source." % info.field_name
            )
        return value

    @model_validator(mode="after")
    def _weights_must_total_one(self) -> "CriteriaIn":
        total = self.weight_resume + self.weight_assessment + self.weight_experience
        if abs(total - 1.0) > 1e-6:
            raise ValueError(
                "Weights must total 1.0 (currently %.4f). GlassBox reports these "
                "as percentages of the final score, so they have to add up."
                % total
            )
        return self


class JobCreateIn(BaseModel):
    title: str = "Senior Full-Stack Engineer"
    description: str = ""
    required_skills: List[str] = []
    preferred_skills: Optional[List[str]] = []
    min_experience: float = 3.0


class JobUpdateIn(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    required_skills: Optional[List[str]] = None
    preferred_skills: Optional[List[str]] = None
    min_experience: Optional[float] = None
    status: Optional[str] = None


class JDIn(BaseModel):
    title: str = "Senior Full-Stack AI/Python Engineer"
    required_skills: List[str]
    min_experience: float


class JDParseRequest(BaseModel):
    title: Optional[str] = None
    job_title: Optional[str] = None
    jd_text: Optional[str] = None
    job_description: Optional[str] = None

    def get_title(self) -> str:
        return self.job_title or self.title or ""

    def get_description(self) -> str:
        return self.job_description or self.jd_text or ""


class CandidateMatchRequest(BaseModel):
    required_skills: List[str]
    candidate_skills: List[str]
    candidate_evidence: List[str] = []
    candidate_raw_text: str = ""
    skill_subskills_map: Optional[Dict[str, List[str]]] = None



class SelectionToggleRequest(BaseModel):
    job_id: str = "job_001"
    candidate_id: str


class SelectionStatusRequest(BaseModel):
    job_id: str = "job_001"
    candidate_id: str
    status: str
    final_decision: Optional[str] = None

MIN_OVERRIDE_REASON = 10  # characters


class OverrideIn(BaseModel):
    """Only what the recruiter decided and why. The server looks up the rest."""
    candidate_id: str
    recruiter_decision: bool
    reason: Optional[str] = Field("", max_length=1000)
    applicant_message: Optional[str] = Field("", max_length=1000)  # the applicant reads this


class OverrideAuditRequest(BaseModel):
    proxy_group_a: str = "has_gap"
    proxy_group_b: str = "no_gap"


# ---------------------------------------------------------------------------
# Local Resume & Skill Extraction
# ---------------------------------------------------------------------------

KNOWN_SKILLS = [
    "Python", "React", "SQL", "FastAPI", "Machine Learning", "System Design",
    "Cloud/AWS", "Communication", "TypeScript", "Node.js", "Docker",
    "Kubernetes", "PostgreSQL", "Java", "C++", "Go", "Rust", "NLP",
    "Data Pipelines", "GraphQL", "Git", "DevOps", "Microservices"
]

# Other names for the same skill. Only true equivalents belong here: PostgreSQL
# is SQL, but knowing Python is not evidence of FastAPI.
SKILL_ALIASES = {
    "SQL": ["PostgreSQL", "Postgres", "MySQL", "SQLite", "SQL Server"],
    "PostgreSQL": ["Postgres"],
    "Cloud/AWS": ["AWS", "Amazon Web Services"],
    "Machine Learning": ["Deep Learning"],
    "Node.js": ["NodeJS"],
    "Kubernetes": ["K8s"],
    "NLP": ["Natural Language Processing"],
    "Data Pipelines": ["Data Pipeline"],
    "Go": ["Golang"],
}


def _skill_pattern(skill: str):
    # Lookarounds rather than \b, which never matches after the "+" in "C++".
    names = "|".join(re.escape(n) for n in [skill] + SKILL_ALIASES.get(skill, []))
    if skill == "Go":
        # The language, not the verb: capitalised and not "Go to" or "Go-to".
        return re.compile(r"(?<!\w)(?:Go(?![\w-]|\s+to\b)|[Gg]olang(?!\w))")
    return re.compile(r"(?<!\w)(?:%s)(?!\w)" % names, re.IGNORECASE)


_SKILL_PATTERNS = {skill: _skill_pattern(skill) for skill in KNOWN_SKILLS}


# Another name a job may use for exactly the same known skill. SKILL_ALIASES cannot
# be read backwards for this: MySQL is SQL, but SQL is not evidence of MySQL.
SAME_SKILL = {
    "natural language processing": "NLP",
    "aws": "Cloud/AWS",
    "amazon web services": "Cloud/AWS",
    "k8s": "Kubernetes",
    "nodejs": "Node.js",
    "postgres": "PostgreSQL",
    "golang": "Go",
}


@functools.lru_cache(maxsize=1024)
def _job_skill_pattern(skill: str):
    """How a skill named by a job may be written in a resume."""
    known = SAME_SKILL.get(skill.lower()) or next((k for k in KNOWN_SKILLS if k.lower() == skill.lower()), None)
    if known:
        return _SKILL_PATTERNS[known]
    if len(skill) <= 2:
        # R, C: exact capitals, and not the start of C++, C# or R&D.
        return re.compile(r"(?<![\w&])%s(?![\w+#&])" % re.escape(skill))
    words = [re.escape(w) for w in re.split(r"[\s/-]+", skill) if w]
    if not words:
        return re.compile(r"(?!)")  # only punctuation: names nothing
    if len(words) > 1:  # "ML Pipelines" is also "ML pipeline" and "ML-pipelines"
        words[-1] = re.sub(r"s$", "", words[-1]) + "s?"
    return re.compile(r"(?<!\w)%s(?![\w+#])" % r"[\s/-]*".join(words), re.IGNORECASE)


def skills_in(text: str, job_skills=()) -> List[str]:
    """Skills this text names: the known ones, and any the job itself asks for.

    Without the job's own list, someone who wrote "PyTorch" got no credit from a job
    that requires PyTorch, only because it was not in KNOWN_SKILLS.
    """
    found = [skill for skill, pattern in _SKILL_PATTERNS.items() if pattern.search(text)]
    have = {s.lower() for s in found}
    for skill in (s.strip() for s in job_skills):
        if skill and skill.lower() not in have and _job_skill_pattern(skill).search(text):
            found.append(skill)
            have.add(skill.lower())
    return found


# ---------------------------------------------------------------------------
# PARSING INTEGRITY CHECK
#
# Both upload paths stuff extraction failures into extracted_text as a string
# ("PDF parsing notice: ...") and carry on, so junk silently reaches skill
# extraction and corrupts that candidate's score with no visible signal. This
# runs between extraction and extract_candidate_from_text() to flag suspect
# input. It only FLAGS -- it never rejects, never mutates the text, and never
# changes how good input is processed. The recruiter decides what to do.
# ---------------------------------------------------------------------------

# Error strings the existing extraction blocks write into extracted_text.
PARSING_ERROR_MARKERS = ("PDF parsing notice:", "Error reading PDF:")

MIN_RESUME_CHARS = 50          # below this there is no usable resume content
MIN_ALPHA_RATIO = 0.30         # letters / total chars; catches binary-ish garble
MIN_UNIQUE_WORD_RATIO = 0.20   # distinct / total words; catches repeated junk
MIN_WORDS_FOR_REPETITION = 20  # don't judge repetition on a handful of words


def check_parsing_integrity(extracted_text: str, filename: str) -> dict:
    """
    Assess whether extracted resume text looks like real resume content.

    Returns {"status": "OK"|"LOW_CONFIDENCE", "reasons": [...], "char_count": N,
    "alpha_ratio": 0.xx, ...}. Reasons are recruiter-facing sentences, not codes.
    Never raises -- a check that throws would reintroduce the silent failure.
    """
    try:
        text = (extracted_text or "").strip()
        reasons = []

        char_count = len(text)
        alpha_count = sum(1 for ch in text if ch.isalpha())
        alpha_ratio = round(alpha_count / char_count, 4) if char_count else 0.0

        words = re.findall(r"[A-Za-z']+", text.lower())
        total_words = len(words)
        unique_words = len(set(words))
        unique_word_ratio = round(unique_words / total_words, 4) if total_words else 0.0

        # (b) An extraction error was recorded instead of resume text.
        # Checked first: it is the most specific and most actionable reason.
        if any(text.startswith(m) for m in PARSING_ERROR_MARKERS):
            reasons.append(
                "The file could not be read; a parser error was recorded instead of resume text."
            )

        # (a) Empty, or far too short to be a resume.
        if char_count == 0:
            reasons.append("No text could be extracted from the file.")
        elif char_count < MIN_RESUME_CHARS:
            reasons.append(
                f"Only {char_count} characters of text were extracted "
                f"(a readable resume should have at least {MIN_RESUME_CHARS})."
            )
        # (c) Low alphabetic ratio => garbled output, or an image-only scan.
        # In the elif so a too-short resume isn't flagged twice for the same cause.
        elif alpha_ratio < MIN_ALPHA_RATIO:
            reasons.append(
                f"Only {alpha_ratio:.0%} of the extracted characters are letters, which suggests "
                f"garbled output or a scanned/image-only PDF with no text layer."
            )

        # (d) Very few distinct words => repeated filler / junk.
        if total_words >= MIN_WORDS_FOR_REPETITION and unique_word_ratio < MIN_UNIQUE_WORD_RATIO:
            reasons.append(
                f"The extracted text is highly repetitive ({unique_words} distinct words "
                f"across {total_words}), which usually indicates junk output."
            )

        return {
            "status": "LOW_CONFIDENCE" if reasons else "OK",
            "reasons": reasons,
            "char_count": char_count,
            "alpha_ratio": alpha_ratio,
            "unique_word_ratio": unique_word_ratio,
            "filename": filename,
        }
    except Exception as e:
        # A crash here must not take the upload down, but it also must not look
        # like a clean pass -- report it as low confidence.
        return {
            "status": "LOW_CONFIDENCE",
            "reasons": [f"The parsing integrity check could not complete ({type(e).__name__})."],
            "char_count": 0,
            "alpha_ratio": 0.0,
            "unique_word_ratio": 0.0,
            "filename": filename,
        }


def note_extraction_gaps(integrity: dict, gaps: List[str]) -> dict:
    """Add what the parser could not find to the integrity result shown to recruiters."""
    if not gaps:
        return integrity
    return {**integrity, "status": "LOW_CONFIDENCE", "reasons": integrity["reasons"] + gaps}


def extract_candidate_from_text(text: str, candidate_id: str, candidate_name: str = "", job_skills=()) -> Dict[str, Any]:
    lower_text = text.lower()

    # 1. Skill Extraction
    found_skills = skills_in(text, job_skills)
    # No recognised skills means none. This used to credit Python, SQL and
    # Communication to any resume the parser could not read.

    # 2. Years of Experience Extraction
    # A stated total wins over dates. None means the resume says neither: that is
    # recorded as zero and flagged for a person, never replaced with a guess.
    years = resume_dates.stated_years(text)
    if years is None:
        years = resume_dates.years_from_dates(text)
    experience_stated = years is not None
    years_exp = years or 0.0

    # 3. Evidence Snippets
    evidence = []
    for line in text.split("\n"):
        line_clean = line.strip()
        if len(line_clean) > 20 and skills_in(line_clean, job_skills):
            evidence.append(line_clean[:120])
            if len(evidence) >= 4:
                break

    # 4. College & Tier
    # Audit-only. Whole words: "mit" is also inside "committed" and "submit".
    def mentions(names):
        return any(re.search(r"\b" + re.escape(k) + r"\b", lower_text) for k in names)

    college = "Not stated"
    college_tier = "unknown"
    if mentions(["stanford", "berkeley", "mit", "harvard", "iit", "columbia", "georgia tech", "illinois"]):
        college_tier = "tier1"
        college = "Top Tier University"
    elif mentions(["community college", "city college", "metro"]):
        college_tier = "tier3"
        college = "Community College"

    gap_match = re.search(r"gap[:\s]+(\d+)\s*months?", lower_text)
    employment_gap = int(gap_match.group(1)) if gap_match else 0

    email_match = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", text)
    email = email_match.group(0) if email_match else ""

    # What could not be read, in words a recruiter can act on.
    gaps = []
    if not found_skills:
        gaps.append("No recognised skills were found, so none were credited.")
    if not experience_stated:
        gaps.append("No work experience dates or totals were found, so experience is recorded as 0 "
                    "until someone checks.")

    return {
        "id": candidate_id,
        "name": candidate_name or f"Candidate {candidate_id}",
        "email": email,
        "phone": "",
        "location": "",
        "extraction_gaps": gaps,
        "skills": found_skills,
        "years_experience": years_exp,
        "evidence_snippets": evidence,
        "college": college,
        "college_tier": college_tier,
        "employment_gap_months": employment_gap,
        "zip_code": "unknown",
    }


# ---------------------------------------------------------------------------
# GENERAL API ENDPOINTS
# ---------------------------------------------------------------------------

@app.on_event("startup")
def _announce_security_posture():
    """State the interim authorization posture in the log at boot.

    An operator must be able to see, without reading code, whether privileged
    operations are currently reachable by anyone.
    """
    banner = security.startup_banner()
    if banner:
        print(banner)


@app.on_event("startup")
def _start_public_demo():
    message = demo_mode.start(get_conn, default_org_context(), load_full_demo)
    demo_mode.erase_old_visitors(get_conn, default_org_context(), sample_candidate_ids())
    if message:
        print(message)


@app.on_event("startup")
def _warm_ranking_cache():
    """Pre-compute rankings in the background so the first click isn't the slow one.

    Loads the embedding model and fills _ST_EMBED_CACHE for every job without
    blocking server startup. Failures are ignored -- the normal request path
    simply computes on demand, exactly as before.
    """
    import threading

    def _warm():
        try:
            conn = get_conn()
            job_ids = repositories.jobs.list_job_ids(conn, default_org_context())
            conn.close()
            rank()
            for jid in job_ids:
                rank(job_id=jid)
        except Exception:
            pass

    threading.Thread(target=_warm, name="glassbox-rank-warmup", daemon=True).start()


@app.get("/health")
def health():
    """
    Liveness + dependency health for the demo status indicator.

    Extends the original payload (every previous key is still present) with a
    per-dependency `checks` block. This endpoint must never raise: each check is
    isolated so a failing dependency is reported as ok=false rather than a 500,
    which is the whole point of surfacing it during a live demo.
    """
    checks = {}

    # --- Database connectivity -------------------------------------------------
    # Trivial SELECT 1 first, so a connection failure is distinguishable from a
    # schema/query problem in the richer stats below.
    db_ok = False
    candidates = []
    jd = None
    criteria = None
    override_count = None
    revealed_count = None
    submissions_count = None

    try:
        conn = get_conn()
        try:
            conn.execute("SELECT 1").fetchone()
            db_ok = True
            override_count = repositories.overrides.count_events(conn, default_org_context())
            revealed_count = repositories.candidates.count_revealed_identities(conn, default_org_context())
            submissions_count = repositories.candidates.count_assessment_submissions(
                conn, default_org_context())
        finally:
            conn.close()
        checks["database"] = {"ok": True, "detail": "Postgres connection OK" if on_server() else f"SQLite connection OK ({DB_PATH.name})"}
    except Exception as e:
        checks["database"] = {
            "ok": False,
            # Exception type only — the message can contain absolute paths.
            "detail": f"{'Postgres' if on_server() else 'SQLite'} unavailable ({type(e).__name__})",
        }

    # Loader helpers touch the DB too; keep them from breaking the endpoint.
    if db_ok:
        try:
            candidates = load_candidates_from_db()
            jd = load_jd_from_db()
            criteria = load_evaluation_criteria()
        except Exception:
            pass

    # --- Gemini API configuration ---------------------------------------------
    # Reuses ai.llm_service.is_gemini_configured(): presence + format only.
    # Deliberately does NOT make a live call, so polling never burns quota.
    try:
        gemini_ok = is_gemini_configured()
        checks["gemini_api"] = {
            "ok": gemini_ok,
            "detail": (
                "API key present and well-formed (not validated against the live API)"
                if gemini_ok
                else "GEMINI_API_KEY is missing or still a placeholder"
            ),
        }
    except Exception as e:
        checks["gemini_api"] = {"ok": False, "detail": f"Configuration check failed ({type(e).__name__})"}

    overall = "healthy" if all(c["ok"] for c in checks.values()) else "degraded"

    return {
        # NOTE: previously the literal "ok"; now "healthy" / "degraded" so a
        # caller can distinguish a reachable-but-impaired backend.
        "status": overall,
        "checks": checks,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "brand": "Glass Box",
        "team": "ArchiTechs",
        "db_path": "postgres" if on_server() else str(DB_PATH),
        "candidate_count": len(candidates),
        "override_event_count": override_count,
        "identities_revealed_count": revealed_count,
        "assessment_submissions_count": submissions_count,
        "has_jd": jd is not None,
        "evaluation_criteria_locked": criteria.is_locked if criteria else None,
        "mode": "offline-deterministic-blind",
    }


def refuse_clearing_shared_demo():
    """One visitor to the public demo must not wipe what the others can see."""
    user = access.current_user.get()
    if user and demo_mode.is_demo_account(user) and demo_mode.keeps_data():
        raise HTTPException(403, "Visitors share this demo, so its data cannot be cleared here.")


def sample_candidate_ids():
    ids = set()
    for path in (SAMPLE_DATA_PATH, SAMPLE_DATA_ML_PATH):
        ids.update(c["id"] for c in json.loads(path.read_text(encoding="utf-8"))["candidates"])
    return ids


@app.post("/seed-sample")
def seed_sample(request: Request, both_jobs: bool = False):
    """Populates SQLite with the Controlled Synthetic Demonstration Dataset."""
    security.require_preauth_privilege(request, security.OP_SEED_DEMO)
    refuse_clearing_shared_demo()
    return load_full_demo() if both_jobs else load_sample_data()


def _seed_candidate(conn, ctx, c, job_id):
    """Add one sample applicant. Everyone starts blind (identity_revealed = 0)."""
    cursor = conn.cursor()
    cursor.execute(
        """INSERT INTO candidate_core
           (organization_id, id, job_id, skills, years_experience, evidence_snippets, assessment_score,
            assessment_skill_evidence, raw_resume_text, evidence_sources)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (ctx.organization_id, c["id"], job_id, json.dumps(c["skills"]), c["years_experience"], json.dumps(c.get("evidence_snippets", [])),
         float(c["assessment_score"]), json.dumps(c.get("assessment_skill_evidence", {})),
         # Demo resume text, where the dataset supplies it. Skills, experience
         # and assessment scores still come from the dataset, so merit values
         # and rankings are unchanged by this column.
         c.get("resume_text", ""),
         evidence_sources.record(c.get("evidence_snippets", []), evidence_sources.DEMO, evidence_sources.DEMO))
    )
    cursor.execute(
        """INSERT INTO candidate_audit
           (organization_id, candidate_id, job_id, name, email, phone, location, college, college_tier,
            employment_gap_months, zip_code, identity_revealed)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)""",
        (ctx.organization_id, c["id"], job_id, c["name"], c.get("email", ""), c.get("phone", ""), c.get("location", ""),
         c.get("college", "Not stated"), c.get("college_tier", "tier2"),
         c.get("employment_gap_months", 0), c.get("zip_code", "zip_94103"))
    )
    # Log initial timeline
    repositories.timeline.log_event(
        conn, ctx, c["id"], "Resume Submitted", "Complete",
        "Resume parsed and technical qualifications extracted.", job_id=job_id, actor=actors.SYSTEM)
    repositories.timeline.log_event(
        conn, ctx, c["id"], "Identity Masked", "Active",
        "Identity attributes isolated in secure vault for blind review.", job_id=job_id, actor=actors.SYSTEM)
    repositories.timeline.log_event(
        conn, ctx, c["id"], "Assessment Completed", "Complete",
        f"Role assessment completed with {int(c['assessment_score']*100)}% evidence score.", job_id=job_id, actor=actors.SYSTEM)


def load_full_demo():
    """The sample data plus applicants for the second job.

    load_sample_data stays the fixed 20-person set that the ranking snapshots and
    the accuracy benchmark are measured on.
    """
    result = load_sample_data()
    people = json.loads(SAMPLE_DATA_ML_PATH.read_text(encoding="utf-8"))["candidates"]
    conn = get_conn()
    for c in people:
        _seed_candidate(conn, default_org_context(), c, "job_002")
    conn.commit()
    conn.close()
    total = result["candidate_count"] + len(people)
    return {**result, "candidate_count": total,
            "disclaimer": f"Demo dataset: {total} invented candidates across 2 jobs. No recruiter decisions are included."}


def load_sample_data():
    if not SAMPLE_DATA_PATH.exists():
        raise HTTPException(500, "sample_data.json not found")

    data = json.loads(SAMPLE_DATA_PATH.read_text(encoding="utf-8"))

    conn = get_conn()
    cursor = conn.cursor()

    # Clear every table of candidate history for THIS organization, not just the
    # ones seeded below, so reseeded C01..C20 start clean. Job-level question
    # banks are left alone, and another organization's data is never touched.
    ctx = default_org_context()
    try:
        repositories.demo.clear_organization_data(
            conn, ctx, include_jobs=True, include_job_question_banks=False
        )
    except repositories.demo.DemoResetRefused as e:
        conn.close()
        raise HTTPException(status_code=409, detail=str(e))

    # Seed initial quality feedback events + 1 flagged proxy bias item for demonstration
    sample_feedbacks = [
        ("C01", "job_001", "CORRECT", "RESUME_ANALYSIS", "FastAPI Evidence", 5, "Accurately extracted 50k RPS FastAPI project evidence.", "MATCHED", "LOGGED", ""),
        ("C02", "job_001", "CORRECT", "SKILL_MATCH", "Python", 5, "Python skills correctly verified against GitHub projects.", "MATCHED", "LOGGED", ""),
        ("C03", "job_001", "INCORRECT", "SKILL_MATCH", "Kubernetes", 2, "Candidate resume only mentions Docker containerization; no Kubernetes cluster administration.", "MISSING", "LOGGED", ""),
        ("C04", "job_001", "INCORRECT", "SKILL_MATCH", "Kubernetes", 1, "Resume shows Docker compose; no production Kubernetes deployment.", "MISSING", "LOGGED", ""),
        ("C05", "job_001", "PARTIALLY_CORRECT", "QUESTION_GENERATION", "FastAPI Scenario", 4, "Question scenario is realistic but rubric could emphasize connection timeout parameters.", "PARTIAL", "LOGGED", ""),
        ("C06", "job_001", "CORRECT", "ANSWER_EVALUATION", "SQL Concurrency", 5, "Evaluation correctly noted absence of prepared statement handling.", "0.92", "LOGGED", ""),
        ("C07", "job_001", "INCORRECT", "SKILL_MATCH", "Gap Penalty", 1, "Candidate has a 6-month employment gap so their ranking should be reduced.", "MISSING", "PROXY_BIAS_RISK", "Feedback references protected demographic/proxy factor 'gap'. Quarantined from learning.")
    ]
    for fb in sample_feedbacks:
        cursor.execute(
            """INSERT INTO ai_feedback (organization_id, candidate_id, job_id, feedback_type, ai_feature, target,
                                       rating, comment, corrected_value, status, bias_flag_reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (ctx.organization_id,) + tuple(fb)
        )

    # Job 1: Senior Backend Engineer (GH-2026-001)
    jd_data = data["jd"]
    job_id = "job_001"
    job_code = "GH-2026-001"
    cursor.execute(
        """INSERT INTO job_descriptions (organization_id, id, title, required_skills, min_experience)
           VALUES (?, 1, ?, ?, ?)""",
        (ctx.organization_id, "Senior Backend Engineer", json.dumps(["Python", "FastAPI", "SQL", "System Design", "Cloud/AWS", "Communication", "React", "Machine Learning"]), jd_data["min_experience"])
    )
    cursor.execute(
        """INSERT INTO job_openings (organization_id, id, job_code, title, description, required_skills,
                                    preferred_skills, min_experience, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Open')""",
        (ctx.organization_id, job_id, job_code, "Senior Backend Engineer",
         "Senior Backend Engineer opening focusing on high-concurrency FastAPI microservices, PostgreSQL architectures, and distributed systems.",
         json.dumps(["Python", "FastAPI", "SQL", "System Design", "Cloud/AWS", "Communication", "React", "Machine Learning"]),
         json.dumps(["Docker", "Kubernetes", "GraphQL", "Redis"]), 4.0)
    )

    # Job 2: Machine Learning Engineer (GH-2026-002) - SECOND DEMO JOB
    ml_skills = ["Python", "PyTorch", "Machine Learning", "Natural Language Processing", "Model Deployment", "ML Pipelines"]
    ml_pref = ["Transformers", "Embeddings", "FastAPI", "Docker", "AWS", "MLOps"]
    cursor.execute(
        """INSERT INTO job_openings (organization_id, id, job_code, title, description, required_skills,
                                    preferred_skills, min_experience, status)
           VALUES (?, 'job_002', 'GH-2026-002', 'Machine Learning Engineer',
           'We are looking for a Machine Learning Engineer to design, develop, deploy, and maintain production machine learning systems. Strong Python, PyTorch, NLP, model evaluation, and serving pipelines required.',
           ?, ?, 3.0, 'Open')""",
        (ctx.organization_id, json.dumps(ml_skills), json.dumps(ml_pref))
    )

    for c in data["candidates"]:
        _seed_candidate(conn, ctx, c, job_id)

    conn.commit()
    conn.close()

    return {
        "status": "success",
        "dataset_type": "Controlled Synthetic Demonstration Dataset",
        "job_code": job_code,
        "candidate_count": len(data["candidates"]),
        "override_event_count": 0,
        "identities_revealed_count": 0,
        "is_demo": True,
        "disclaimer": "Demo dataset — 20 candidate profiles loaded. No recruiter events seeded. All override/identity events must be performed by the recruiter.",
    }


def next_candidate_index(conn, ctx: Optional[OrgContext] = None) -> int:
    """Next free numeric suffix for a generated candidate ID (C01, C02, ...).

    Delegates to the candidate repository so ID generation is scoped to one
    organization. The rule itself is unchanged: highest existing C<number> plus
    one, never a row count, so gaps or explicitly numbered imports cannot cause
    a generated ID to collide.
    """
    return repositories.candidates.next_candidate_index(conn, ctx or default_org_context())


# Clearing candidate history is no longer done here. It happens in
# repositories.demo.clear_organization_data, which carries an organization id,
# deletes child rows through their scoped parent, and refuses to run against a
# non-demo organization. The unscoped "DELETE FROM <every table>" helper that
# used to live here was removed on purpose: keeping it would leave an easy way
# to bypass the tenancy chokepoint and empty every organization at once.


@app.post("/reset")
def reset_database(request: Request):
    """Clears the demo organization's jobs, candidates, decisions, overrides and timeline.

    This is scoped to one organization. It used to run bare DELETE statements,
    which meant "empty the whole database" regardless of who asked -- with more
    than one organization sharing the database that is data loss, so the delete
    now carries an organization id and refuses to run against an organization
    that is not flagged as a demo one.
    """
    security.require_preauth_privilege(request, security.OP_RESET_DEMO)
    refuse_clearing_shared_demo()
    conn = get_conn()
    ctx = default_org_context()
    try:
        repositories.demo.clear_organization_data(conn, ctx, include_jobs=True)
    except repositories.demo.DemoResetRefused as e:
        conn.close()
        raise HTTPException(status_code=409, detail=str(e))
    conn.commit()
    conn.close()
    return {
        "status": "reset",
        "candidate_count": 0,
        "job_count": 0,
        "override_event_count": 0,
        "identities_revealed_count": 0,
        "message": "All jobs, assessment data, recruiter decisions, and audit events cleared."
    }


# ---------------------------------------------------------------------------
# JOB OPENINGS APIS
# ---------------------------------------------------------------------------

@app.get("/jobs")
def list_jobs():
    """Returns all job openings with real computed recruitment pipeline metrics."""
    conn = get_conn()
    ctx = default_org_context()
    rows = repositories.jobs.list_jobs(conn, ctx)
    jobs = []
    for r in rows:
        cand_count = repositories.candidates.count_candidates(conn, ctx, r["id"])
        screened_count = cand_count
        selected_count = repositories.selections.count_by_status(conn, ctx, r["id"], ("REJECTED",), negate=True)
        revealed_count = repositories.candidates.count_revealed_for_job(conn, ctx, r["id"])
        final_interview_count = repositories.selections.count_by_status(conn, ctx, r["id"], ("FINAL_INTERVIEW",))
        rejected_count = repositories.selections.count_by_status(conn, ctx, r["id"], ("REJECTED",))
        decision_count = repositories.overrides.count_events(conn, ctx, "job_id = ?", (r["id"],))
        
        jobs.append({
            "id": r["id"],
            "job_code": r["job_code"],
            "title": r["title"],
            "description": r["description"],
            "required_skills": json.loads(r["required_skills"]) if r["required_skills"] else [],
            "preferred_skills": json.loads(r["preferred_skills"]) if r["preferred_skills"] else [],
            "min_experience": float(r["min_experience"]),
            "status": r["status"] or "Open",
            "candidates_count": cand_count,
            "screened_count": screened_count,
            "selected_count": selected_count,
            "revealed_count": revealed_count,
            "final_interview_count": final_interview_count,
            "rejected_count": rejected_count,
            "decisions_count": decision_count,
            "test_coverage": assessment_coverage(json.loads(r["required_skills"]) if r["required_skills"] else []),
            "created_at": r["created_at"]
        })
    conn.close()
    return {"jobs": jobs, "total_jobs": len(jobs)}


@app.get("/job/{job_id}")
def get_job(job_id: str):
    """Returns a specific job opening with requirements."""
    conn = get_conn()
    ctx = default_org_context()
    r = find_job_row(conn, job_id)
    if not r:
        conn.close()
        raise HTTPException(404, "Job opening not found.")
    cand_count = repositories.candidates.count_candidates(conn, ctx, r["id"])
    criteria = load_evaluation_criteria()
    conn.close()
    return {
        "id": r["id"],
        "job_code": r["job_code"],
        "title": r["title"],
        "description": r["description"],
        "required_skills": json.loads(r["required_skills"]) if r["required_skills"] else [],
        "preferred_skills": json.loads(r["preferred_skills"]) if r["preferred_skills"] else [],
        "min_experience": float(r["min_experience"]),
        "status": r["status"] or "Open",
        "candidates_count": cand_count,
        "created_at": r["created_at"],
        # Told to applicants before they apply.
        "score_weights": {"skills": criteria.weight_resume, "assessment": criteria.weight_assessment,
                          "experience": criteria.weight_experience},
    }


@app.post("/job/create")
def create_job(req: JobCreateIn):
    """Creates a new Job Opening entity with confirmed requirements."""
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    # Generated per organization, keeping the readable job_NNN format.
    job_id = repositories.jobs.next_job_id(conn, ctx)
    job_code = f"GH-{datetime.now().year}-{repositories.jobs.count_jobs(conn, ctx) + 1:03d}"

    cursor.execute(
        """INSERT INTO job_openings
           (organization_id, id, job_code, title, description, required_skills, preferred_skills,
            min_experience, status)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Open')""",
        (ctx.organization_id, job_id, job_code, req.title, req.description,
         json.dumps(req.required_skills), json.dumps(req.preferred_skills or []), req.min_experience)
    )

    # Set as active JD for ranking / assessment. Scoped to this organization, so
    # creating a job here can never clear another organization's active JD.
    cursor.execute("DELETE FROM job_descriptions WHERE organization_id = ?", (ctx.organization_id,))
    cursor.execute(
        """INSERT INTO job_descriptions (organization_id, id, title, required_skills, min_experience)
           VALUES (?, 1, ?, ?, ?)""",
        (ctx.organization_id, req.title, json.dumps(req.required_skills), req.min_experience)
    )

    repositories.ledger.append(conn, ctx, "JOB_CREATED", job_id,
                               {"required_skills": req.required_skills, "min_experience": req.min_experience})
    conn.commit()
    conn.close()

    return {
        "status": "success",
        "job_id": job_id,
        "job_code": job_code,
        "title": req.title,
        "description": req.description,
        "required_skills": req.required_skills,
        "preferred_skills": req.preferred_skills or [],
        "min_experience": req.min_experience,
        "status_label": "Open",
        "candidates_count": 0,
        "message": f"Job Opening {job_code} created successfully."
    }


@app.put("/job/{job_id}")
@app.post("/job/{job_id}/update")
def update_job(job_id: str, req: JobUpdateIn):
    """Updates an existing Job Opening entity without duplicating or changing ID/code."""
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    row = repositories.jobs.get_job(conn, ctx, job_id)
    if not row:
        conn.close()
        raise HTTPException(404, "Job opening not found.")

    target_id = row["id"]
    new_title = req.title if req.title is not None else row["title"]
    new_desc = req.description if req.description is not None else row["description"]
    new_req_skills = req.required_skills if req.required_skills is not None else (json.loads(row["required_skills"]) if row["required_skills"] else [])
    new_pref_skills = req.preferred_skills if req.preferred_skills is not None else (json.loads(row["preferred_skills"]) if row["preferred_skills"] else [])
    new_min_exp = req.min_experience if req.min_experience is not None else float(row["min_experience"])
    new_status = req.status if req.status is not None else (row["status"] or "Open")

    cursor.execute(
        """UPDATE job_openings
           SET title = ?, description = ?, required_skills = ?, preferred_skills = ?, min_experience = ?, status = ?
           WHERE organization_id = ? AND id = ?""",
        (new_title, new_desc, json.dumps(new_req_skills), json.dumps(new_pref_skills), new_min_exp, new_status,
         ctx.organization_id, target_id)
    )

    # Also update active job_descriptions table, for this organization only.
    cursor.execute("DELETE FROM job_descriptions WHERE organization_id = ?", (ctx.organization_id,))
    cursor.execute(
        """INSERT INTO job_descriptions (organization_id, id, title, required_skills, min_experience)
           VALUES (?, 1, ?, ?, ?)""",
        (ctx.organization_id, new_title, json.dumps(new_req_skills), new_min_exp)
    )

    repositories.ledger.append(conn, ctx, "JOB_UPDATED", target_id,
                               {"required_skills": new_req_skills, "min_experience": new_min_exp, "status": new_status})
    conn.commit()
    conn.close()

    return {
        "status": "success",
        "job_id": target_id,
        "job_code": row["job_code"],
        "title": new_title,
        "description": new_desc,
        "required_skills": new_req_skills,
        "preferred_skills": new_pref_skills,
        "min_experience": new_min_exp,
        "status_label": new_status,
        "message": "Role updated successfully."
    }


# ---------------------------------------------------------------------------
# CANDIDATE-FACING APIS
# ---------------------------------------------------------------------------

MAX_UPLOAD_BYTES = 4 * 1024 * 1024  # Vercel refuses requests over 4.5 MB itself


async def read_upload(upload: UploadFile) -> bytes:
    """Read an uploaded file, refusing one larger than MAX_UPLOAD_BYTES."""
    content = await upload.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"{upload.filename} is larger than the 4 MB limit.")
    return content


@app.post("/candidate/apply")
async def candidate_apply(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    job_id: Optional[str] = Form("job_001"),
    phone: Optional[str] = Form(""),
    location: Optional[str] = Form(""),
    college: Optional[str] = Form("Not stated"),
    college_tier: Optional[str] = Form("unknown"),
    employment_gap_months: Optional[int] = Form(0),
    resume_file: Optional[UploadFile] = File(None),
    resume_text: Optional[str] = Form(None)
):
    """
    Candidate Submission:
    Parses resume locally, separates decision features from PII, logs timeline.

    Sent again with the private link of an application for the same job, it
    corrects that application instead of adding a second one.
    """
    conn = get_conn()
    ctx = default_org_context()

    # A client may send either the canonical job id (job_001) or the human job
    # code (GH-2026-001). Resolve to the canonical id so stored rows are always
    # comparable; an unknown reference keeps the previous literal fallback.
    job_id = repositories.jobs.resolve_job_id(conn, ctx, job_id or "job_001",
                                              default=job_id or "job_001")

    link_token = request.headers.get(access.APPLICATION_HEADER, "")
    candidate_id = repositories.applicants.find_by_link(conn, ctx, passwords.token_id(link_token)) if link_token else None
    if candidate_id and repositories.candidates.get_candidate(conn, ctx, candidate_id)["job_id"] != job_id:
        candidate_id = None
    correcting = candidate_id is not None
    if correcting and (repositories.candidates.get_assessment_submission(conn, ctx, candidate_id)
                       or repositories.selections.find_for_candidate(conn, ctx, candidate_id, job_id)
                       or any(d["candidate_id"] == candidate_id
                              for d in repositories.overrides.list_latest_decisions(conn, ctx))):
        conn.close()
        raise HTTPException(409, "Your application is already being considered, so the resume can no longer be changed. "
                                 "Use \"Ask a person to look again\" if something is wrong.")
    if not correcting:
        candidate_id = f"C{next_candidate_index(conn, ctx):02d}"

    extracted_text, hidden_text = resume_files.clean(resume_text or "")
    if resume_file:
        try:
            read = resume_files.read(await read_upload(resume_file), resume_file.filename)
            extracted_text, hidden_text = extracted_text + read.text, read.hidden
        except HTTPException:
            raise
        except Exception as e:
            extracted_text = f"PDF parsing notice: {e}"

    # Flag suspect extraction BEFORE the text reaches skill/evidence parsing.
    # This only annotates; extraction itself is unchanged either way.
    integrity = check_parsing_integrity(
        extracted_text, resume_file.filename if resume_file else "pasted-text"
    )

    jd = load_jd_for_job(job_id)
    cand_parsed = extract_candidate_from_text(
        extracted_text, candidate_id=candidate_id, candidate_name=name, job_skills=jd.required_skills if jd else ())
    integrity = note_extraction_gaps(
        integrity, [w for w in [resume_files.warning(hidden_text)] if w] + cand_parsed["extraction_gaps"])
    projects_detected = len(cand_parsed.get("evidence_snippets", []))

    core = {
        "skills": json.dumps(cand_parsed["skills"]),
        "years_experience": cand_parsed["years_experience"],
        "evidence_snippets": json.dumps(cand_parsed["evidence_snippets"]),
        "raw_resume_text": extracted_text,
        "parsing_integrity_status": integrity["status"],
        "parsing_integrity_reasons": json.dumps(integrity["reasons"]),
        "evidence_sources": evidence_sources.record(
            cand_parsed["evidence_snippets"], evidence_sources.TEXT_RULES, evidence_sources.RESUME),
    }
    identity = {
        "name": name, "email": email, "phone": phone, "location": location, "college": college,
        "college_tier": college_tier, "employment_gap_months": employment_gap_months,
    }
    if correcting:
        repositories.candidates.correct_application(conn, ctx, candidate_id, core, identity)
    else:
        repositories.candidates.create_candidate(
            conn, ctx, candidate_id, job_id=job_id, assessment_score=0.0, assessment_skill_evidence="{}", **core)
        repositories.candidates.create_identity(
            conn, ctx, candidate_id, job_id=job_id, zip_code="unknown", **identity)
        link_token = passwords.new_token()
        repositories.applicants.set_link(conn, ctx, candidate_id, passwords.token_id(link_token))

    repositories.timeline.log_event(
        conn, ctx, candidate_id, "Resume Corrected" if correcting else "Resume Submitted", "Complete",
        f"Resume parsed. Detected {len(cand_parsed['skills'])} skills and {cand_parsed['years_experience']}y experience.",
        actor=actors.candidate())
    if not correcting:
        repositories.timeline.log_event(
            conn, ctx, candidate_id, "Identity Masked", "Active", "Identity attributes isolated in vault. Blind screening ID assigned.", actor=actors.SYSTEM)
        repositories.timeline.log_event(
            conn, ctx, candidate_id, "Assessment Pending", "In Progress", "Awaiting role-specific technical assessment submission.", actor=actors.SYSTEM)

    # Submission is never blocked -- the flag is recorded for the recruiter.
    if integrity["status"] == "LOW_CONFIDENCE":
        repositories.timeline.log_event(
            conn, ctx, candidate_id, "Parsing Integrity Warning", "Flagged", " ".join(integrity["reasons"]), actor=actors.SYSTEM)

    conn.commit()
    conn.close()

    return {
        "status": "success",
        "candidate_id": candidate_id,
        # Shown once and stored only as a hash: the candidate's key to this application.
        "application_token": link_token,
        "blind_label": f"Candidate #{candidate_id.replace('C', '')}",
        "skills_detected": cand_parsed["skills"],
        "years_experience": cand_parsed["years_experience"],
        "projects_detected": projects_detected,
        "evidence_snippets": cand_parsed["evidence_snippets"],
        "college": cand_parsed.get("college", "Not stated"),
        "parsing_integrity": integrity,
        "message": "Resume analyzed successfully. Please review the extracted qualifications and continue to the assessment."
    }


# ---------------------------------------------------------------------------
# PROTECTED ATTRIBUTE ENDPOINTS (compliance / accommodation pipeline)
#
# Deliberately separate from every merit endpoint. These values are stored in
# their own table, are never joined into ranking, blind screening, candidate
# cards or Gemini payloads, and are only ever populated from what a candidate
# declares -- nothing here infers them.
# ---------------------------------------------------------------------------

class ProtectedAttributesIn(BaseModel):
    """Candidate-declared protected attributes.

    verification_status is intentionally absent: it is system-controlled and a
    candidate cannot choose it.
    """
    community_category: Optional[str] = None
    community_certificate_ref: Optional[str] = None
    disability_status: Optional[str] = None
    disability_category: Optional[str] = None
    disability_percentage: Optional[float] = None
    udid_certificate_ref: Optional[str] = None
    accommodation_request: Optional[str] = None
    consent_given: bool = False


def _protected_row_to_model(row) -> CandidateProtectedAttributes:
    return CandidateProtectedAttributes(
        candidate_id=row["candidate_id"],
        community_category=row["community_category"],
        community_certificate_ref=row["community_certificate_ref"],
        disability_status=row["disability_status"],
        disability_category=row["disability_category"],
        disability_percentage=row["disability_percentage"],
        udid_certificate_ref=row["udid_certificate_ref"],
        accommodation_request=row["accommodation_request"],
        consent_given=bool(row["consent_given"]),
        verification_status=row["verification_status"] or "Not provided",
    )


@app.post("/candidate/{candidate_id}/protected-attributes")
def upsert_protected_attributes(candidate_id: str, payload: ProtectedAttributesIn):
    """Create or update a candidate's declared protected attributes.

    Consent is required when anything is actually declared. Choosing
    "Prefer not to disclose" (or leaving fields blank) is always allowed and
    needs no consent. Nothing is inferred from other candidate data.
    """
    conn = get_conn()
    ctx = default_org_context()
    exists = repositories.candidates.candidate_exists(conn, ctx, candidate_id)
    if not exists:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Candidate {candidate_id} not found.")

    try:
        declared = CandidateProtectedAttributes(
            candidate_id=candidate_id,
            community_category=payload.community_category,
            community_certificate_ref=payload.community_certificate_ref,
            disability_status=payload.disability_status,
            disability_category=payload.disability_category,
            disability_percentage=payload.disability_percentage,
            udid_certificate_ref=payload.udid_certificate_ref,
            accommodation_request=payload.accommodation_request,
            consent_given=bool(payload.consent_given),
            # System-controlled; never taken from the request body.
            verification_status=resolve_verification_status(
                payload.community_certificate_ref, payload.udid_certificate_ref
            ),
        )
    except ValueError as e:
        conn.close()
        raise HTTPException(status_code=422, detail=str(e))

    if declared.has_declaration() and not declared.consent_given:
        conn.close()
        raise HTTPException(
            status_code=400,
            detail=("Consent is required to store community or disability information. "
                    "You may instead select 'Prefer not to disclose'."),
        )

    # Stored through the compliance repository, scoped to this organization.
    # Every value comes from the validated declaration; nothing is inferred here.
    repositories.protected_attributes.upsert_declaration(conn, ctx, declared)

    # Compliance trail only; the timeline never records the declared values.
    repositories.timeline.log_event(
        conn, ctx, candidate_id, "Protected Attributes Declared", "Recorded",
        "Candidate declaration stored in the compliance pipeline. "
        "Not used in screening, scoring or ranking.", actor=actors.candidate())
    conn.commit()
    conn.close()

    return {
        "status": "success",
        "candidate_id": candidate_id,
        "verification_status": declared.verification_status,
        "consent_given": declared.consent_given,
        "message": ("Declaration stored separately from merit evaluation. "
                    "It is not used to calculate the screening score."),
    }


@app.get("/candidate/{candidate_id}/protected-attributes")
def get_protected_attributes(candidate_id: str, request: Request):
    """Read a candidate's declared protected attributes (compliance use only).

    Guarded: this returns declared community and disability information, which is
    special-category data. The Protected Attribute Firewall keeps these values out
    of scoring, ranking and AI payloads, and that is unchanged -- but nothing
    previously stopped an anonymous caller simply reading them here. No UI screen
    consumes this endpoint, so the guard removes an exposure without removing a
    workflow. It becomes the Compliance role's right in Phase 3F.
    """
    security.require_preauth_privilege(request, security.OP_READ_PROTECTED)
    conn = get_conn()
    ctx = default_org_context()
    exists = repositories.candidates.candidate_exists(conn, ctx, candidate_id)
    row = repositories.protected_attributes.get_declaration(conn, ctx, candidate_id)
    if row:
        repositories.ledger.append(conn, ctx, "PROTECTED_DATA_READ", candidate_id)
        conn.commit()
    conn.close()

    if not exists:
        raise HTTPException(status_code=404, detail=f"Candidate {candidate_id} not found.")

    if not row:
        return {
            "candidate_id": candidate_id,
            "declared": False,
            "verification_status": "Not provided",
            "attributes": None,
            "message": "No protected attributes declared for this candidate.",
        }

    declared = _protected_row_to_model(row)
    return {
        "candidate_id": candidate_id,
        "declared": True,
        "verification_status": declared.verification_status,
        "attributes": declared.model_dump(),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "message": "Compliance record. Excluded from screening, scoring and ranking.",
    }


@app.get("/protected-attributes/allowed-values")
def protected_attribute_options():
    """Options for the candidate-facing declaration form."""
    return {
        "community_categories": list(COMMUNITY_CATEGORIES),
        "disability_statuses": list(DISABILITY_STATUSES),
        "verification_statuses": list(VERIFICATION_STATUSES),
        "protected_fields": sorted(PROTECTED_FIELDS),
        "notice": ("Optional and confidential. This information is separated from merit "
                   "evaluation and is not used to calculate your screening score."),
    }


@app.get("/candidate/assessment")
def get_candidate_assessment(request: Request, candidate_id: Optional[str] = None, job_id: Optional[str] = None):
    """Returns the 5-8 question role-specific technical assessment.

    Uses the candidate's own role (or the given job) when provided; otherwise the
    global JD, as before.
    """
    if candidate_id:
        access.require_applicant(request, get_conn, default_org_context, candidate_id)
        jd = load_jd_for_candidate(candidate_id)
    else:
        jd = load_jd_for_job(job_id)
    if not jd:
        jd = JobDescription(
            title="Senior Full-Stack AI/Python Engineer",
            required_skills=["Python", "React", "SQL", "FastAPI", "Machine Learning", "System Design", "Cloud/AWS", "Communication"],
            min_experience=4.0
        )
    
    questions = generate_assessment_for_jd(jd.required_skills)
    
    safe_questions = public_questions(questions)

    return {
        "role_title": jd.title,
        "total_questions": len(safe_questions),
        "questions": safe_questions,
        "instructions": "This short technical assessment generates verified role-specific evidence. Select the best answer for each scenario."
    }


@app.post("/candidate/assessment/submit")
def submit_candidate_assessment(req: AssessmentSubmitIn, request: Request):
    """
    Evaluates candidate assessment answers deterministically.
    Updates candidate core record with verified skill evidence and logs timeline.
    """
    access.require_applicant(request, get_conn, default_org_context, req.candidate_id)

    # Score against the SAME question set the candidate was shown: the one built
    # from their own role's required skills (see GET /job/{job_id}/assessment).
    jd = load_jd_for_candidate(req.candidate_id)
    if not jd:
        raise HTTPException(400, "No active job description found.")

    questions = generate_assessment_for_jd(jd.required_skills)
    results = score_assessment_submission(questions, req.answers)

    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()

    if repositories.candidates.get_assessment_submission(conn, ctx, req.candidate_id):
        conn.close()
        # Results are shown to the candidate, so repeat attempts would let the
        # answers be found by elimination.
        raise HTTPException(409, "This assessment has already been submitted.")

    # Update candidate core
    repositories.candidates.update_assessment(
        conn, ctx, req.candidate_id,
        assessment_score=results["overall_score"],
        assessment_skill_evidence=json.dumps(results["skill_scores"]))

    # Store submission trace
    repositories.candidates.save_assessment_submission(
        conn, ctx, req.candidate_id,
        answers=json.dumps(req.answers),
        overall_score=results["overall_score"],
        skill_scores=json.dumps(results["skill_scores"]),
        breakdown=json.dumps(results["breakdown"]))

    # Log timeline event
    repositories.timeline.log_event(
        conn, ctx, req.candidate_id, "Assessment Completed", "Complete", f"Submitted {results['total_questions']} technical questions. Overall assessment evidence: {int(results['overall_score']*100)}%.", actor=actors.candidate())
    repositories.timeline.log_event(
        conn, ctx, req.candidate_id, "Under Review", "Active", "Multi-source evidence compiled for blind HR review.", actor=actors.SYSTEM)

    conn.commit()
    conn.close()

    return {
        "status": "success",
        "candidate_id": req.candidate_id,
        "message": "Your assessment and application have been successfully submitted for blind initial review.",
        "questions_answered": len(req.answers),
        "total_questions": results["total_questions"]
    }


@app.get("/application")
def get_own_application(request: Request):
    """What a private link opens. The link alone says whose application it is."""
    return get_candidate_status(request.state.applicant)


@app.delete("/application")
def erase_own_application(request: Request):
    """The applicant withdraws, and what GlassBox holds about them is deleted."""
    candidate_id = request.state.applicant
    conn = get_conn()
    try:
        repositories.erasure.erase_application(conn, default_org_context(), candidate_id, actors.candidate())
        conn.commit()
    finally:
        conn.close()
    return {"status": "erased", "application": candidate_id, "recovery_copies": on_server()}


@app.get("/candidate/status/{candidate_id}")
def get_candidate_status(candidate_id: str):
    """Returns application progress for the candidate dashboard."""
    conn = get_conn()
    ctx = default_org_context()
    cand = repositories.candidates.get_candidate(conn, default_org_context(), candidate_id)
    sub = repositories.candidates.get_assessment_submission(conn, ctx, candidate_id)
    conn.close()
    jd = load_jd_for_candidate(candidate_id)

    if not cand:
        raise HTTPException(404, f"Candidate {candidate_id} not found.")

    return {
        "candidate_id": candidate_id,
        "job_id": cand["job_id"],
        "role_title": jd.title if jd else "Software Engineer",
        "stages": {
            "resume_submitted": True,
            "assessment_completed": sub is not None,
            "under_review": True
        },
        "skills_detected": json.loads(cand["skills"]) if cand["skills"] else [],
        "years_experience": cand["years_experience"],
        "status_message": "Application & evidence submitted. Your profile is in the blind screening queue." if sub else "Assessment pending. Please complete your assessment."
    }


# ---------------------------------------------------------------------------
# HR-FACING APIS
# ---------------------------------------------------------------------------

@app.get("/evaluation-criteria")
def get_evaluation_criteria():
    criteria = load_evaluation_criteria()
    return {
        "weight_resume": criteria.weight_resume,
        "weight_assessment": criteria.weight_assessment,
        "weight_experience": criteria.weight_experience,
        "is_locked": criteria.is_locked,
        "explanation": "Criteria weights defined before candidate evaluation to ensure auditability and prevent post-hoc metric shifting."
    }


@app.post("/evaluation-criteria")
def update_evaluation_criteria(req: CriteriaIn, request: Request):
    """Change the scoring weights.

    Two guarantees that the earlier version of this endpoint only claimed:

    1. ``is_locked`` is *enforced*. GlassBox reports the formula as locked in
       /health and in every exported audit report; that assertion was previously
       decorative, because this endpoint rewrote the weights whatever the flag
       said. While the stored row is locked, a weight change is refused. Clearing
       the lock is a separate call that may not also change weights, so altering
       the formula always takes two deliberate, separately auditable steps.
    2. It is a privileged operation. Altering the weights re-scores and re-ranks
       every candidate, so it belongs with the other guarded operations rather
       than being callable by any client that can reach the port.
    """
    security.require_preauth_privilege(request, security.OP_UPDATE_CRITERIA)
    user = access.current_user.get()
    if user and demo_mode.is_demo_account(user):
        # Visitors share one demo, and loading the sample data does not restore the formula.
        raise HTTPException(403, "The scoring formula cannot be changed in the public demo.")

    conn = get_conn()
    cursor = conn.cursor()
    row = cursor.execute(
        """SELECT weight_resume, weight_assessment, weight_experience, is_locked
             FROM evaluation_criteria WHERE id = 1"""
    ).fetchone()

    if row is None:
        conn.close()
        raise HTTPException(
            status_code=404,
            detail="Evaluation criteria have not been initialised.",
        )

    changed = [
        name
        for name, proposed, stored in (
            ("weight_resume", req.weight_resume, row["weight_resume"]),
            ("weight_assessment", req.weight_assessment, row["weight_assessment"]),
            ("weight_experience", req.weight_experience, row["weight_experience"]),
        )
        if abs(float(proposed) - float(stored)) > 1e-9
    ]

    if changed and bool(row["is_locked"]):
        conn.close()
        raise HTTPException(
            status_code=409,
            detail=(
                "The evaluation formula is locked, so %s cannot be changed. "
                "Clear the lock first with a request that sets is_locked to false "
                "and leaves the weights untouched, then submit the new weights. "
                "The formula is reported as locked in /health and in exported "
                "audit reports, so changing it has to be deliberate."
                % ", ".join(changed)
            ),
        )

    cursor.execute(
        """UPDATE evaluation_criteria 
           SET weight_resume = ?, weight_assessment = ?, weight_experience = ?, is_locked = ? 
           WHERE id = 1""",
        (req.weight_resume, req.weight_assessment, req.weight_experience, int(req.is_locked))
    )
    repositories.ledger.append(conn, default_org_context(), "FORMULA_UPDATED", "evaluation_criteria",
                               {"before": dict(row), "after": req.model_dump()})
    conn.commit()
    conn.close()
    return {
        "status": "updated",
        "criteria": req.model_dump(),
        "weights_changed": changed,
    }


# ---------------------------------------------------------------------------
# DEDICATED AI LAYER APIS (Local Offline Processing)
# ---------------------------------------------------------------------------

def offline_extract_jd_requirements(title: str, description: str) -> dict:
    """Extracts structured role requirements from JD text using offline deterministic NLP & regex rules."""
    text = description or ""
    
    # 1. Experience extraction
    exp_match = re.search(r"(\d+(?:\.\d+)?)\+?\s*(?:years|yrs|year)", text, re.IGNORECASE)
    min_exp = float(exp_match.group(1)) if exp_match else 0.0
    
    # 2. Known tech skills dictionary for robust extraction
    tech_skills_bank = [
        "Python", "FastAPI", "React", "SQL", "PostgreSQL", "SQLite", "Docker", "AWS",
        "Kubernetes", "TypeScript", "JavaScript", "REST APIs", "Git", "System Design",
        "Machine Learning", "PyTorch", "TensorFlow", "Node.js", "GraphQL", "Redis",
        "CI/CD", "Linux", "Microservices", "Java", "C++", "Go", "Pandas", "Scikit-Learn"
    ]
    
    found_skills = []
    for skill in tech_skills_bank:
        if re.search(r"\b" + re.escape(skill) + r"\b", text, re.IGNORECASE):
            if skill not in found_skills:
                found_skills.append(skill)
            
    # Also extract bullets under Requirements / Qualifications
    lines = text.split("\n")
    req_bullets = []
    is_req_section = False
    for line in lines:
        l = line.strip()
        if re.search(r"requirements|qualifications|must have", l, re.IGNORECASE):
            is_req_section = True
            continue
        if re.search(r"preferred|nice to have|benefits|about us", l, re.IGNORECASE):
            is_req_section = False
            continue
        if is_req_section and l.startswith(("-", "•", "*")):
            clean_bullet = l.lstrip("-•* ").strip()
            if clean_bullet:
                req_bullets.append(clean_bullet)
                
    final_req_skills = found_skills[:5]
    pref_skills = [s for s in found_skills if s not in final_req_skills][:4]
    return {
        "status": "success",
        "title": title,
        "job_title": title,
        "required_skills": final_req_skills,
        "preferred_skills": pref_skills,
        "min_experience": min_exp,
        "minimum_experience": min_exp,
        "competencies": final_req_skills,
        "responsibilities": req_bullets[:5],
        "assessment_topics": final_req_skills[:4],
        "model_used": "Deterministic NLP Extractor (Offline Fallback)",
        "message": "Role requirements extracted successfully." if final_req_skills else "No known skills were found in this description."
    }

@app.post("/ai/analyze-jd")
def ai_analyze_jd_endpoint(req: JDParseRequest):
    """
    AI Job Description Analyzer:
    Extracts structured role requirements, competencies, experience, education,
    and assessment areas via Gemini / Gemma LLM with strict validation.
    """
    title = req.get_title()
    description = req.get_description()
    if not description.strip():
        raise HTTPException(400, "Job description text cannot be empty.")

    try:
        result = ai_llm_analyze_jd(title, description)
        return result.model_dump() if hasattr(result, "model_dump") else result.dict()
    except Exception:
        # Fallback to deterministic NLP offline extractor
        return offline_extract_jd_requirements(title, description)


@app.post("/ai/analyze-resume")
async def ai_analyze_resume_endpoint(
    candidate_id: Optional[str] = Form(None),
    resume_file: Optional[UploadFile] = File(None),
    resume_text: Optional[str] = Form(None),
    job_id: Optional[str] = Form("job_001")
):
    """
    Real AI Resume Analyzer:
    1. Retrieves candidate raw text (from candidate_id or direct upload / text).
    2. Isolates and strips all PII (Name, Email, Phone, Location, College, ZIP).
    3. Sends sanitized text to Gemini LLM to extract structured evidence.
    4. Validates structured JSON via Pydantic (ResumeAnalysisResponse).
    5. Returns the reading for a person to look at. Nothing is stored or scored.
    """
    raw_text = resume_text or ""
    cand_id = candidate_id

    # If candidate_id is provided, fetch existing raw text from candidate_core
    if cand_id:
        conn = get_conn()
        row = repositories.candidates.get_candidate(conn, default_org_context(), cand_id)
        conn.close()
        if not row:
            raise HTTPException(404, f"Candidate {cand_id} not found in database.")
        if "raw_resume_text" in row.keys() and row["raw_resume_text"]:
            raw_text = row["raw_resume_text"]
        else:
            old_skills = json.loads(row["skills"]) if row["skills"] else []
            old_snips = json.loads(row["evidence_snippets"]) if row["evidence_snippets"] else []
            raw_text = f"Candidate Profile\nExperience: {row['years_experience']} years.\nSkills: {', '.join(old_skills)}.\nProjects:\n" + "\n".join(f"- {s}" for s in old_snips)

    elif resume_file:
        content = await read_upload(resume_file)
        try:
            raw_text = resume_files.read(content, resume_file.filename).text
        except Exception as e:
            raise HTTPException(400, f"The file could not be read: {e}")

    if not raw_text.strip():
        raise HTTPException(400, "No resume content provided. Please provide candidate_id, resume_text, or resume_file.")

    # 1. Isolate PII: Only sanitized text goes to the LLM
    identity_record, sanitized_text = isolate_pii(raw_text)

    # 2. Requirements of the relevant role: the candidate's own role when
    #    analysing a stored candidate, otherwise the job_id supplied with the upload.
    jd = load_jd_for_candidate(cand_id) if cand_id else load_jd_for_job(job_id)
    req_skills = jd.required_skills if jd else ["Python", "React", "SQL", "FastAPI", "System Design"]

    # 3. Call Gemini LLM for structured evidence extraction.
    #    Guard first: nothing carrying protected attributes may reach Gemini.
    assert_merit_only(
        {"candidate_id": cand_id or "C01", "resume_text": sanitized_text, "job_requirements": req_skills},
        context="Gemini resume analysis",
    )
    try:
        ai_response = ai_llm_analyze_resume(
            sanitized_text=sanitized_text,
            candidate_id=cand_id or "C01",
            job_requirements=req_skills
        )
    except AIServiceUnavailableError as e:
        raise HTTPException(503, f"AI resume analysis unavailable: {str(e)}")
    except Exception as e:
        raise HTTPException(500, f"AI resume analysis error: {str(e)}")

    # Never saved: Gemini's reading must not change anyone's skills, experience or score.
    return ai_response.model_dump() if hasattr(ai_response, "model_dump") else ai_response.dict()


@app.post("/ai/match-candidate")
def ai_match_candidate_endpoint(req: CandidateMatchRequest):
    """
    Step 3: AI-Enhanced Semantic Skill & Evidence Matcher
    Uses local SentenceTransformer dense vector embeddings to match requirements against candidate evidence.
    """
    details = compute_detailed_semantic_evidence_matches(
        required_skills=req.required_skills,
        candidate_skills=req.candidate_skills,
        candidate_evidence_snippets=req.candidate_evidence,
        candidate_raw_text=req.candidate_raw_text,
        skill_subskills_map=req.skill_subskills_map
    )
    matched_count = sum(1 for d in details if d["state"] == "MATCHED")
    partial_count = sum(1 for d in details if d["state"] == "PARTIAL")
    missing_count = sum(1 for d in details if d["state"] == "MISSING")
    unclear_count = sum(1 for d in details if d["state"] == "UNCLEAR")
    
    total = len(details) or 1
    match_ratio = round((matched_count + 0.5 * partial_count) / total, 3)

    return {
        "status": "success",
        "overall_match_ratio": match_ratio,
        "matched_count": matched_count,
        "partial_count": partial_count,
        "missing_count": missing_count,
        "unclear_count": unclear_count,
        "requirements": details
    }


# ---------------------------------------------------------------------------
# RESUME STABILITY AUDIT (candidate-level)
#
# Re-runs the existing local extraction + scoring + semantic-matching pipeline
# over content-preserving perturbations of a candidate's stored resume text, and
# reports whether the outputs moved.
#
# Everything happens in memory. The audit never writes to candidate_core and
# never calls /reanalyze, which updates the stored record.
# Gemini is not used -- the audited pipeline is the deterministic local one.
# ---------------------------------------------------------------------------

STABILITY_PIPELINE_IDENTITY = "local-deterministic-extraction + semantic-evidence-matching"


def _stability_model_identity() -> str:
    """Which matcher actually backs this run; results are only comparable within one."""
    try:
        model = get_embedding_model()
    except Exception:
        return "unavailable"
    if model is None:
        return "deterministic-nlp-fallback"
    if isinstance(model, str):
        return model  # e.g. "TFIDF_FALLBACK"
    return getattr(model, "name_or_path", None) or "SentenceTransformer(all-MiniLM-L6-v2)"


def _evaluate_resume_text(text, *, candidate_id, stored_row, jd, criteria, peers):
    """Score one version of a resume in memory.

    Extraction, scoring and semantic matching all reuse the existing production
    functions. Assessment evidence is taken from the stored record because it
    comes from the assessment, not from the resume text.
    """
    parsed = extract_candidate_from_text(
        text, candidate_id=candidate_id, candidate_name="Candidate", job_skills=jd.required_skills)

    candidate = Candidate(
        id=candidate_id,
        name="Candidate",
        skills=parsed["skills"],
        years_experience=float(parsed["years_experience"] or 0.0),
        assessment_score=float(stored_row["assessment_score"] or 0.0),
        assessment_skill_evidence=json.loads(stored_row["assessment_skill_evidence"]) if stored_row["assessment_skill_evidence"] else {},
    )

    # Rank this in-memory candidate against the candidate's real peers, whose
    # stored records are read but never modified.
    ranked = rank_candidates(peers + [candidate], jd, criteria)
    scored = next(r for r in ranked if r["candidate_id"] == candidate_id)

    matches = compute_detailed_semantic_evidence_matches(
        required_skills=jd.required_skills,
        candidate_skills=parsed["skills"],
        candidate_evidence_snippets=parsed["evidence_snippets"],
        candidate_raw_text=text,
    )

    return {
        "final_score": scored["final_score"],
        "skill_score": scored["skill_score"],
        "assessment_score": scored["assessment_score"],
        "exp_score": scored["exp_score"],
        "rank": scored["rank"],
        "skills": parsed["skills"],
        "years_experience": float(parsed["years_experience"] or 0.0),
        "states": resume_stability.evidence_state_map(matches),
    }


def _run_resume_stability_audit(candidate_id: str) -> Dict[str, Any]:
    conn = get_conn()
    row = repositories.candidates.get_candidate(conn, default_org_context(), candidate_id)
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Candidate {candidate_id} not found.")

    # Merit-only payload: the audit obeys the protected attribute firewall too.
    merit = build_ai_candidate_payload(row)
    resume_text = merit["resume_text"]
    if not (resume_text or "").strip():
        conn.close()
        return {
            "candidate_id": candidate_id,
            "available": False,
            "message": "Stability audit unavailable — no stored resume text.",
        }

    job_id = row["job_id"]
    jd = load_jd_for_job(job_id)
    if not jd:
        conn.close()
        raise HTTPException(status_code=400, detail="No job description available for this candidate.")
    criteria = load_evaluation_criteria()
    peers = [c for c in load_candidates_from_db(job_id) if c.id != candidate_id]

    baseline = _evaluate_resume_text(
        resume_text, candidate_id=candidate_id, stored_row=row, jd=jd, criteria=criteria, peers=peers)

    results = []
    for perturbation in resume_stability.generate_perturbations(resume_text):
        if perturbation["error"] or perturbation["text"] is None:
            results.append({
                "perturbation_type": perturbation["perturbation_type"],
                "label": perturbation["label"],
                "error": perturbation["error"] or "Perturbation produced no text.",
                "text_changed": False,
                "content_preserved": None,
            })
            continue

        evaluated = _evaluate_resume_text(
            perturbation["text"], candidate_id=candidate_id, stored_row=row,
            jd=jd, criteria=criteria, peers=peers)
        flips = resume_stability.compare_states(baseline["states"], evaluated["states"])
        delta = resume_stability.skills_delta(baseline["skills"], evaluated["skills"])

        results.append({
            "perturbation_type": perturbation["perturbation_type"],
            "label": perturbation["label"],
            "text_changed": perturbation["changed_text"],
            "content_preserved": resume_stability.preserves_content(resume_text, perturbation["text"]),
            "score": evaluated["final_score"],
            "score_delta": round(evaluated["final_score"] - baseline["final_score"], 4),
            "skill_component_delta": round(evaluated["skill_score"] - baseline["skill_score"], 4),
            "assessment_component_delta": round(evaluated["assessment_score"] - baseline["assessment_score"], 4),
            "experience_component_delta": round(evaluated["exp_score"] - baseline["exp_score"], 4),
            "rank": evaluated["rank"],
            "rank_delta": evaluated["rank"] - baseline["rank"],
            "state_flip_count": len(flips),
            "evidence_diff": flips,
            "skills_added": delta["added"],
            "skills_removed": delta["removed"],
            "years_experience_delta": round(evaluated["years_experience"] - baseline["years_experience"], 3),
            "error": None,
        })

    scored_results = [r for r in results if r.get("error") is None]
    max_score_delta = max((abs(r["score_delta"]) for r in scored_results), default=0.0)
    max_rank_delta = max((abs(r["rank_delta"]) for r in scored_results), default=0)
    total_flips = sum(r["state_flip_count"] for r in scored_results)
    verdict = resume_stability.verdict_for(max_score_delta, max_rank_delta, total_flips)
    model_identity = _stability_model_identity()

    # Run header is stored through the stability repository so the run is owned
    # by an organization. The audit methodology above is untouched.
    ctx = default_org_context()
    run_id = repositories.stability.insert_run(
        conn, ctx,
        candidate_id=candidate_id, job_id=job_id,
        baseline_score=baseline["final_score"], baseline_rank=baseline["rank"],
        perturbation_count=len(results),
        max_score_delta=max_score_delta, max_rank_delta=max_rank_delta,
        state_flip_count=total_flips, verdict=verdict,
        pipeline_identity=STABILITY_PIPELINE_IDENTITY, model_identity=model_identity,
    )
    cursor = conn.cursor()
    for r in results:
        cursor.execute(
            """INSERT INTO resume_stability_results
               (run_id, perturbation_type, label, score, score_delta, skill_component_delta,
                assessment_component_delta, experience_component_delta, rank, rank_delta,
                state_flip_count, evidence_diff, skills_added, skills_removed,
                years_experience_delta, content_preserved, text_changed, error)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_id, r["perturbation_type"], r["label"], r.get("score"), r.get("score_delta"),
             r.get("skill_component_delta"), r.get("assessment_component_delta"),
             r.get("experience_component_delta"), r.get("rank"), r.get("rank_delta"),
             r.get("state_flip_count"), json.dumps(r.get("evidence_diff", [])),
             json.dumps(r.get("skills_added", [])), json.dumps(r.get("skills_removed", [])),
             r.get("years_experience_delta"),
             None if r.get("content_preserved") is None else int(r["content_preserved"]),
             int(bool(r.get("text_changed"))), r.get("error"))
        )
    conn.commit()
    conn.close()

    return {
        "candidate_id": candidate_id,
        "available": True,
        "run_id": run_id,
        "job_id": job_id,
        "blind_label": f"Candidate #{str(candidate_id).replace('C', '')}",
        "baseline_score": baseline["final_score"],
        "baseline_rank": baseline["rank"],
        "baseline_components": {
            "skill_evidence_match": baseline["skill_score"],
            "technical_assessment_score": baseline["assessment_score"],
            "experience_match_score": baseline["exp_score"],
        },
        "perturbation_count": len(results),
        "max_score_delta": max_score_delta,
        "max_rank_delta": max_rank_delta,
        "state_flip_count": total_flips,
        "verdict": verdict,
        "interpretation": resume_stability.verdict_interpretation(verdict, len(results)),
        "pipeline_identity": STABILITY_PIPELINE_IDENTITY,
        "model_identity": model_identity,
        "results": results,
        "disclaimer": ("Measures stability under the presentation perturbations tested here only. "
                       "A review signal for humans, not a finding of bias or misconduct."),
    }


@app.post("/candidate/{candidate_id}/stability-audit")
def run_stability_audit(candidate_id: str):
    """Run a resume stability audit. Read-only with respect to candidate records."""
    return _run_resume_stability_audit(candidate_id)


@app.get("/candidate/{candidate_id}/stability-audit")
def get_stability_audit(candidate_id: str):
    """Latest stored stability audit for a candidate, plus earlier run headers."""
    conn = get_conn()
    ctx = default_org_context()
    exists = repositories.candidates.get_candidate(conn, ctx, candidate_id)
    if not exists:
        conn.close()
        raise HTTPException(status_code=404, detail=f"Candidate {candidate_id} not found.")

    run = repositories.stability.latest_run(conn, ctx, candidate_id)

    if not run:
        has_text = bool((exists["raw_resume_text"] or "").strip())
        conn.close()
        return {
            "candidate_id": candidate_id,
            "available": False,
            "has_run": False,
            "can_run": has_text,
            "message": ("No stability audit has been run yet."
                        if has_text else "Stability audit unavailable — no stored resume text."),
        }

    rows = repositories.stability.run_results(conn, ctx, run["run_id"])
    history = repositories.stability.run_history(conn, ctx, candidate_id, limit=10)
    conn.close()

    return {
        "candidate_id": candidate_id,
        "available": True,
        "has_run": True,
        "can_run": True,
        "run_id": run["run_id"],
        "job_id": run["job_id"],
        "blind_label": f"Candidate #{str(candidate_id).replace('C', '')}",
        "baseline_score": run["baseline_score"],
        "baseline_rank": run["baseline_rank"],
        "perturbation_count": run["perturbation_count"],
        "max_score_delta": run["max_score_delta"],
        "max_rank_delta": run["max_rank_delta"],
        "state_flip_count": run["state_flip_count"],
        "verdict": run["verdict"],
        "interpretation": resume_stability.verdict_interpretation(run["verdict"], run["perturbation_count"]),
        "pipeline_identity": run["pipeline_identity"],
        "model_identity": run["model_identity"],
        "created_at": run["created_at"],
        "results": [
            {
                "perturbation_type": r["perturbation_type"],
                "label": r["label"],
                "score": r["score"],
                "score_delta": r["score_delta"],
                "skill_component_delta": r["skill_component_delta"],
                "assessment_component_delta": r["assessment_component_delta"],
                "experience_component_delta": r["experience_component_delta"],
                "rank": r["rank"],
                "rank_delta": r["rank_delta"],
                "state_flip_count": r["state_flip_count"],
                "evidence_diff": json.loads(r["evidence_diff"]) if r["evidence_diff"] else [],
                "skills_added": json.loads(r["skills_added"]) if r["skills_added"] else [],
                "skills_removed": json.loads(r["skills_removed"]) if r["skills_removed"] else [],
                "years_experience_delta": r["years_experience_delta"],
                "content_preserved": None if r["content_preserved"] is None else bool(r["content_preserved"]),
                "text_changed": bool(r["text_changed"]),
                "error": r["error"],
            }
            for r in rows
        ],
        "history": [dict(h) for h in history],
        "disclaimer": ("Measures stability under the presentation perturbations tested here only. "
                       "A review signal for humans, not a finding of bias or misconduct."),
    }


def evidence_matcher() -> Dict[str, Any]:
    """What is really comparing evidence with skills on this server right now."""
    if get_embedding_model() == "TFIDF_FALLBACK":
        return {"name": "Basic word matching", "measures_meaning": False}
    return {"name": "all-MiniLM-L6-v2", "measures_meaning": True}


@app.get("/candidate/{candidate_id}/evidence-sources")
def get_evidence_sources(candidate_id: str):
    """Where each line of evidence came from, and what matched it to the skills."""
    conn = get_conn()
    row = repositories.candidates.get_candidate(conn, default_org_context(), candidate_id)
    conn.close()
    if not row:
        raise HTTPException(404, f"Candidate {candidate_id} not found.")
    lines = evidence_sources.load(row["evidence_sources"])
    return {"resume_text": lines.pop(evidence_sources.RESUME_TEXT, None), "lines": lines,
            "matcher": evidence_matcher()}


@app.get("/candidate/{candidate_id}/evidence")
def get_candidate_ai_evidence(candidate_id: str):
    """
    Returns the two-part explainability payload:
    1. AI EVIDENCE: Detailed semantic requirement matches (MATCHED, PARTIAL, MISSING, UNCLEAR) with factual evidence snippets.
    2. DECISION LOGIC: How GlassBox converted this evidence into a deterministic score.
    """
    conn = get_conn()
    ctx = default_org_context()
    # Scoped lookups: a candidate belonging to another organization is reported
    # as absent below, exactly like one that does not exist.
    c_row = repositories.candidates.get_candidate(conn, ctx, candidate_id)
    a_row = repositories.candidates.get_candidate_identity(conn, ctx, candidate_id) if c_row else None
    sub_row = repositories.candidates.get_assessment_submission(conn, ctx, candidate_id) if c_row else None
    jd = load_jd_for_job(c_row["job_id"] if c_row else None)
    criteria = load_evaluation_criteria()
    conn.close()

    if not c_row:
        raise HTTPException(404, f"Candidate {candidate_id} not found.")

    # Merit-only payload: explicit allowlist, protected attributes excluded.
    merit = build_ai_candidate_payload(
        c_row,
        skills=json.loads(c_row["skills"]) if c_row["skills"] else [],
        projects=json.loads(c_row["evidence_snippets"]) if c_row["evidence_snippets"] else [],
        assessment_score=float(c_row["assessment_score"] or 0.0),
    )
    skills = merit["skills"]
    evidence_snippets = merit["projects"]
    assessment_score = merit["assessment_score"]
    exp_years = merit["experience"]
    raw_text = merit["resume_text"]

    req_skills = jd.required_skills if jd else ["Python", "React", "SQL", "FastAPI", "System Design"]
    min_exp = jd.min_experience if jd else 4.0

    # Detailed semantic evidence matches
    req_matches = compute_detailed_semantic_evidence_matches(
        required_skills=req_skills,
        candidate_skills=skills,
        candidate_evidence_snippets=evidence_snippets,
        candidate_raw_text=raw_text
    )

    matched_num = sum(1 for m in req_matches if m["state"] == "MATCHED")
    partial_num = sum(1 for m in req_matches if m["state"] == "PARTIAL")
    total_reqs = len(req_matches) or 1
    skill_evidence_score = round((matched_num + 0.5 * partial_num) / total_reqs, 3)
    exp_score = round(min(1.0, exp_years / max(1.0, min_exp)), 3)

    final_score = (
        (criteria.weight_resume * skill_evidence_score) +
        (criteria.weight_assessment * assessment_score) +
        (criteria.weight_experience * exp_score)
    )

    return {
        "candidate_id": candidate_id,
        "blind_label": f"Candidate #{candidate_id.replace('C', '')}",
        "is_revealed": bool(a_row["identity_revealed"]) if a_row else False,
        "ai_evidence": {
            "overall_confidence": round(sum(m["confidence"] for m in req_matches) / total_reqs, 2),
            "semantic_matches": req_matches
        },
        "decision_logic": {
            "formula": "Final Score = 0.50 × Skill/Evidence Match + 0.30 × Assessment Evidence + 0.20 × Experience Match",
            "weights": {
                "resume_skill_evidence": criteria.weight_resume,
                "technical_assessment": criteria.weight_assessment,
                "relevant_experience": criteria.weight_experience,
            },
            "components": {
                "skill_evidence_match": skill_evidence_score,
                "technical_assessment_score": assessment_score,
                "experience_match_score": exp_score,
                "final_score": round(final_score, 3)
            },
            "proxy_invariance_guarantee": "Demographic and proxy attributes (College, Gender, Location, Gap) are strictly excluded from the scoring formula."
        }
    }


@app.get("/candidates/compare")
def compare_candidates(candidate_a: str, candidate_b: str):
    """
    Close-Match Evidence Diff: two candidates' evidence payloads side by side.

    Reuses get_candidate_ai_evidence() directly for both candidates -- the
    semantic matching and decision-logic computation are not duplicated here.
    The "diff" section is plain comparison and subtraction over those two
    payloads; no new scoring happens.

    Works for ANY two candidates, not only close-matched pairs: is_close_match
    is reported for context but never gates the comparison.
    """
    if candidate_a == candidate_b:
        raise HTTPException(status_code=400, detail="Provide two different candidates to compare.")

    conn = get_conn()
    rows = {
        cid: repositories.candidates.get_candidate(conn, default_org_context(), cid)
        for cid in (candidate_a, candidate_b)
    }
    conn.close()

    missing = [cid for cid, row in rows.items() if row is None]
    if missing:
        raise HTTPException(
            status_code=404,
            detail=f"Candidate(s) not found: {', '.join(missing)}."
        )

    # Job scoping is enforced elsewhere in the codebase (ranking, selections,
    # override events are all per-job), and a per-requirement diff is only
    # meaningful against a single requirement set.
    # Resolve each stored job reference (older rows may hold the job_code rather
    # than the id) to the canonical job id before comparing.
    def _canonical_job(ref):
        conn = get_conn()
        row = find_job_row(conn, ref)
        conn.close()
        return row["id"] if row else ref

    job_a = _canonical_job(rows[candidate_a]["job_id"])
    job_b = _canonical_job(rows[candidate_b]["job_id"])
    if job_a != job_b:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Candidates belong to different jobs ({candidate_a}: {job_a}, "
                f"{candidate_b}: {job_b}). Comparison requires a shared requirement set."
            ),
        )

    # Same function that powers GET /candidate/{id}/evidence, called twice.
    evidence_a = get_candidate_ai_evidence(candidate_a)
    evidence_b = get_candidate_ai_evidence(candidate_b)

    # --- per-requirement diff ------------------------------------------------
    matches_a = {m.get("requirement"): m for m in evidence_a["ai_evidence"]["semantic_matches"]}
    matches_b = {m.get("requirement"): m for m in evidence_b["ai_evidence"]["semantic_matches"]}

    # Preserve A's requirement order, then append anything only B has.
    requirements = [m.get("requirement") for m in evidence_a["ai_evidence"]["semantic_matches"]]
    for req_name in matches_b:
        if req_name not in requirements:
            requirements.append(req_name)

    requirement_diffs = []
    for req_name in requirements:
        ma = matches_a.get(req_name)
        mb = matches_b.get(req_name)
        state_a = (ma or {}).get("state")
        state_b = (mb or {}).get("state")
        conf_a = float((ma or {}).get("confidence") or 0.0)
        conf_b = float((mb or {}).get("confidence") or 0.0)
        requirement_diffs.append({
            "requirement": req_name,
            "candidate_a": {
                "state": state_a,
                "confidence": round(conf_a, 3),
                "candidate_evidence": (ma or {}).get("candidate_evidence") or "",
                "reason": (ma or {}).get("reason") or "",
            },
            "candidate_b": {
                "state": state_b,
                "confidence": round(conf_b, 3),
                "candidate_evidence": (mb or {}).get("candidate_evidence") or "",
                "reason": (mb or {}).get("reason") or "",
            },
            "states_differ": state_a != state_b,
            "confidence_delta": round(conf_a - conf_b, 3),
            # Which side is stronger on this requirement, for at-a-glance scanning.
            "stronger": (
                "a" if conf_a > conf_b else "b" if conf_b > conf_a else "tie"
            ),
        })

    # --- decision-logic diff -------------------------------------------------
    comp_a = evidence_a["decision_logic"]["components"]
    comp_b = evidence_b["decision_logic"]["components"]
    weights = evidence_a["decision_logic"]["weights"]

    # Component -> the weight it carries in the final score.
    COMPONENT_WEIGHTS = {
        "skill_evidence_match": "resume_skill_evidence",
        "technical_assessment_score": "technical_assessment",
        "experience_match_score": "relevant_experience",
    }

    component_diffs = []
    for component, weight_key in COMPONENT_WEIGHTS.items():
        va = float(comp_a.get(component) or 0.0)
        vb = float(comp_b.get(component) or 0.0)
        weight = float(weights.get(weight_key) or 0.0)
        delta = va - vb
        component_diffs.append({
            "component": component,
            "weight": weight,
            "candidate_a": round(va, 3),
            "candidate_b": round(vb, 3),
            "delta": round(delta, 3),
            # How much of the final-score gap this component actually accounts for.
            "weighted_delta": round(delta * weight, 4),
        })

    final_a = float(comp_a.get("final_score") or 0.0)
    final_b = float(comp_b.get("final_score") or 0.0)

    # The component with the largest absolute weighted delta is what drove the gap.
    driver = max(component_diffs, key=lambda d: abs(d["weighted_delta"])) if component_diffs else None
    score_driver = None
    if driver and abs(driver["weighted_delta"]) > 0:
        score_driver = {
            "component": driver["component"],
            "weighted_delta": driver["weighted_delta"],
            "favors": "a" if driver["weighted_delta"] > 0 else "b",
        }

    # --- close-match context (reported, never enforced) ----------------------
    is_close_match = False
    try:
        ranking = rank(job_id=job_a)
        by_id = {r.get("candidate_id"): r for r in (ranking.get("results") or [])}
        ra = by_id.get(candidate_a) or {}
        is_close_match = bool(
            ra.get("is_close_match") and ra.get("close_match_with") == candidate_b
        ) or bool(
            (by_id.get(candidate_b) or {}).get("is_close_match")
            and (by_id.get(candidate_b) or {}).get("close_match_with") == candidate_a
        )
    except Exception:
        is_close_match = False

    differing = [d for d in requirement_diffs if d["states_differ"]]

    return {
        "job_id": job_a,
        "candidate_a": evidence_a,
        "candidate_b": evidence_b,
        "is_close_match": is_close_match,
        "diff": {
            "requirement_diffs": requirement_diffs,
            "requirements_compared": len(requirement_diffs),
            "requirements_differing": len(differing),
            "differing_requirements": [d["requirement"] for d in differing],
            "decision_logic_diff": {
                "components": component_diffs,
                "final_score": {
                    "candidate_a": round(final_a, 3),
                    "candidate_b": round(final_b, 3),
                    "delta": round(final_a - final_b, 3),
                },
                "score_driver": score_driver,
            },
        },
    }


@app.post("/ai/skill-intelligence")
def ai_skill_intelligence_endpoint(req: SkillIntelligenceRequest):
    """
    Feature 6: Skill Intelligence
    Synthesizes factual candidate qualification evidence into recruiter insights (Strengths, Skill Depth, Gaps).
    """
    conn = get_conn()
    c_row = repositories.candidates.get_candidate(conn, default_org_context(), req.candidate_id)
    jd = load_jd_for_job(c_row["job_id"] if c_row else None)
    conn.close()

    if not c_row:
        raise HTTPException(404, f"Candidate {req.candidate_id} not found.")

    # Merit-only payload before anything is composed for Gemini.
    merit = build_ai_candidate_payload(
        c_row,
        skills=json.loads(c_row["skills"]) if c_row["skills"] else [],
        projects=json.loads(c_row["evidence_snippets"]) if c_row["evidence_snippets"] else [],
    )
    skills = merit["skills"]
    evidence_snippets = merit["projects"]
    raw_text = merit["resume_text"]

    evidence_str = "\n".join([f"- Skill: {s}" for s in skills] + [f"- {e}" for e in evidence_snippets])
    if raw_text:
        evidence_str += f"\nResume Excerpt:\n{raw_text[:600]}"

    req_skills = jd.required_skills if jd else ["Python", "React", "SQL", "FastAPI", "System Design"]
    title = req.job_title or (jd.title if jd else "Senior Software Engineer")

    assert_merit_only(
        {"candidate_id": req.candidate_id, "job_title": title,
         "job_requirements": req_skills, "candidate_evidence": evidence_str},
        context="Gemini skill intelligence",
    )
    try:
        res = ai_llm_skill_intelligence(
            candidate_id=req.candidate_id,
            job_title=title,
            job_requirements=req_skills,
            candidate_evidence=evidence_str
        )
        return res.model_dump() if hasattr(res, "model_dump") else res.dict()
    except AIServiceUnavailableError as e:
        raise HTTPException(503, f"AI skill intelligence unavailable: {str(e)}")
    except Exception as e:
        raise HTTPException(500, f"AI skill intelligence error: {str(e)}")


def _clean_evidence_snippets(snippets: List[str]) -> List[str]:
    """Normalise evidence snippets before they are stored.

    Splits on real or literal-escaped newlines, strips list bullets, drops empty
    lines and section headers (lines ending in ':'), and de-duplicates while
    preserving order. Clean input passes through unchanged.
    """
    cleaned: List[str] = []
    for snip in snippets or []:
        text = str(snip or "").replace("\\r\\n", "\n").replace("\\n", "\n").replace("\r\n", "\n")
        for line in text.split("\n"):
            line = line.strip()
            if line.startswith(("- ", "* ", "\u2022 ")):
                line = line[2:].strip()
            if not line or line.endswith(":"):
                continue
            if line not in cleaned:
                cleaned.append(line)
    return cleaned


@app.post("/candidate/{candidate_id}/reanalyze")
def reanalyze_candidate_ai(candidate_id: str):
    """
    Re-analyzes an existing candidate's resume against the CURRENT Job Description
    using local text rules and the skill matcher (Gemini is not used), recalculates deterministic GlassBox scores,
    detects material changes (+/-), and logs an auditable timeline event.
    """
    conn = get_conn()
    ctx = default_org_context()
    c_row = repositories.candidates.get_candidate(conn, default_org_context(), candidate_id)
    if not c_row:
        conn.close()
        raise HTTPException(404, f"Candidate {candidate_id} not found.")

    # 1. Fetch the JD of the role this candidate applied to
    jd = load_jd_for_candidate(candidate_id)
    if not jd:
        jd = JobDescription(
            title="Senior Full-Stack AI/Python Engineer",
            required_skills=["Python", "React", "SQL", "FastAPI", "Machine Learning", "System Design", "Cloud/AWS"],
            min_experience=4.0
        )
    criteria = load_evaluation_criteria()

    # Previous State
    old_skills = json.loads(c_row["skills"]) if c_row["skills"] else []
    old_snippets = json.loads(c_row["evidence_snippets"]) if c_row["evidence_snippets"] else []
    old_exp = float(c_row["years_experience"] or 0.0)
    assessment_score = float(c_row["assessment_score"] or 0.0)

    # Previous Score Calculation
    old_quals = {
        "skills": [{"name": s, "evidence": next((e for e in old_snippets if s.lower() in e.lower()), f"Proficiency in {s}")} for s in old_skills],
        "experience_years": old_exp,
        "projects": [{"summary": sn} for sn in old_snippets]
    }
    old_match = match_candidate_against_job(old_quals, jd.required_skills, jd.min_experience)
    prev_final_score = round(
        (criteria.weight_resume * old_match["skill_evidence_score"]) +
        (criteria.weight_assessment * assessment_score) +
        (criteria.weight_experience * old_match["experience_score"]),
        3
    )

    # 2. Re-read resume text
    raw_text = c_row["raw_resume_text"] if "raw_resume_text" in c_row.keys() and c_row["raw_resume_text"] else ""
    if not raw_text or len(raw_text.strip()) < 20:
        # Reconstruct resume text from skills and snippets
        raw_text = f"Candidate Profile\nExperience: {old_exp} years in software engineering.\nSkills: {', '.join(old_skills)}.\nProjects and technical experience:\n" + "\n".join(f"- {sn}" for sn in old_snippets)

    # 3. LLM / AI Resume Analysis against current JD (without PII)
    identity_rec, sanitized_resume = isolate_pii(raw_text)
    new_qualifications = ai_analyze_resume_text(sanitized_resume)
    
    # Extract newly identified skills or updated competencies
    # Read the same way as an application. The resume has not changed, so a skill
    # already credited is never dropped: that used to cost strong candidates a third
    # of their score.
    have = {s.lower() for s in old_skills}
    new_skills = old_skills + [s for s in skills_in(sanitized_resume, jd.required_skills) if s.lower() not in have]
    # Only sentences actually found in the resume. ai_analyze_resume_text() falls
    # back to generic placeholder projects (confidence "Medium") when no sentence
    # matches its verb list; those are not evidence and must never be stored.
    extracted_snippets = [
        p.get("summary", "") for p in new_qualifications.get("projects", [])
        if p.get("confidence") == "High"
    ]
    # Re-analysis refreshes evidence but must not silently discard existing lines:
    # the extractor only keeps sentences containing a handful of verbs, so a
    # line like "Integrated PyTorch models..." would otherwise be lost.
    new_snippets = _clean_evidence_snippets(list(old_snippets) + extracted_snippets)
    if not new_snippets and old_snippets:
        new_snippets = old_snippets
    new_exp = float(new_qualifications.get("experience_years", old_exp))

    # 4. Deterministic Scoring Engine calculation using exact SentenceTransformer matcher
    old_sem_matches = compute_detailed_semantic_evidence_matches(
        required_skills=jd.required_skills,
        candidate_skills=old_skills,
        candidate_evidence_snippets=old_snippets,
        candidate_raw_text=raw_text
    )
    old_matched_c = sum(1 for m in old_sem_matches if m["state"] == "MATCHED")
    old_partial_c = sum(1 for m in old_sem_matches if m["state"] == "PARTIAL")
    old_skill_score = round((old_matched_c + 0.5 * old_partial_c) / (len(old_sem_matches) or 1), 3)
    old_exp_score = round(min(1.0, old_exp / max(1.0, jd.min_experience)), 3)
    prev_final_score = round(
        (criteria.weight_resume * old_skill_score) +
        (criteria.weight_assessment * assessment_score) +
        (criteria.weight_experience * old_exp_score),
        3
    )

    new_sem_matches = compute_detailed_semantic_evidence_matches(
        required_skills=jd.required_skills,
        candidate_skills=new_skills if new_skills else old_skills,
        candidate_evidence_snippets=new_snippets if new_snippets else old_snippets,
        candidate_raw_text=raw_text
    )
    new_matched_c = sum(1 for m in new_sem_matches if m["state"] == "MATCHED")
    new_partial_c = sum(1 for m in new_sem_matches if m["state"] == "PARTIAL")
    new_skill_score = round((new_matched_c + 0.5 * new_partial_c) / (len(new_sem_matches) or 1), 3)
    new_exp_score = round(min(1.0, new_exp / max(1.0, jd.min_experience)), 3)
    new_final_score = round(
        (criteria.weight_resume * new_skill_score) +
        (criteria.weight_assessment * assessment_score) +
        (criteria.weight_experience * new_exp_score),
        3
    )

    # 5. Detect True Material Changes
    material_changes = []
    
    # Check newly matched skills (case-insensitive set comparison)
    old_skills_lower = set(s.lower() for s in old_skills)
    added_skills = [s for s in new_skills if s.lower() not in old_skills_lower]
    for s in added_skills:
        material_changes.append(f"+ {s} experience identified")

    # Check requirement classification status changes
    old_states = {m["requirement"]: m["state"] for m in old_sem_matches}
    for nm in new_sem_matches:
        req = nm["requirement"]
        old_st = old_states.get(req, "MISSING")
        new_st = nm["state"]
        if old_st != new_st:
            if new_st == "MATCHED":
                material_changes.append(f"+ {req} verified as MATCHED")
            elif new_st == "PARTIAL":
                material_changes.append(f"~ {req} updated to PARTIAL")
            elif new_st == "MISSING":
                material_changes.append(f"- {req} classified as MISSING")

    score_delta = round(new_final_score - prev_final_score, 3)
    has_score_change = abs(score_delta) >= 0.005
    has_changes = len(material_changes) > 0 or has_score_change

    # 6. Update database & candidate core record
    kept_snippets = _clean_evidence_snippets(new_snippets if new_snippets else old_snippets)
    repositories.candidates.update_extracted_profile(
        conn, ctx, candidate_id,
        skills=json.dumps(new_skills if new_skills else old_skills),
        years_experience=new_exp,
        evidence_snippets=json.dumps(kept_snippets),
        evidence_sources=evidence_sources.merge(
            c_row["evidence_sources"], old_snippets, kept_snippets,
            evidence_sources.TEXT_RULES, _clean_evidence_snippets))

    # 7. Audit Trail Logging
    change_summary = "; ".join(material_changes) if material_changes else "No material changes detected."
    repositories.feedback.insert_reanalysis(
        conn, ctx,
        candidate_id=candidate_id, job_id=getattr(jd, "id", "job_001"),
        previous_score=prev_final_score, new_score=new_final_score, score_delta=score_delta,
        previous_skills=json.dumps(old_skills), new_skills=json.dumps(new_skills),
        added_skills=json.dumps(added_skills),
        missing_requirements=json.dumps([m for m in material_changes if m.startswith("-")]),
        material_changes=json.dumps(material_changes),
        model_used=f"Text rules + {evidence_matcher()['name']}")

    repositories.timeline.log_event(
        conn, ctx, candidate_id, "Resume Re-Read",
        "Updated" if has_changes else "Unchanged",
        f"Resume re-evaluated against current JD. Score: {int(round(prev_final_score*100))}% -> {int(round(new_final_score*100))}% (Δ {score_delta:+.3f}). {change_summary}")

    conn.commit()
    conn.close()

    has_score_change = abs(score_delta) >= 0.005

    # Build AI model metadata and aggregate confidence from semantic matches
    overall_confidence = round(
        (sum(m.get("confidence", 0.0) for m in new_sem_matches) / len(new_sem_matches))
        if new_sem_matches else 0.0, 3
    )
    semantic_evidence = new_sem_matches

    return {
        "status": "success",
        "candidate_id": candidate_id,
        "has_changes": has_changes,
        "has_score_change": has_score_change,
        "previous_score": prev_final_score,
        "new_score": new_final_score,
        "score_delta": score_delta,
        "previous_score_pct": f"{prev_final_score * 100:.1f}",
        "new_score_pct": f"{new_final_score * 100:.1f}",
        "material_changes": material_changes,
        "ai_model": evidence_matcher()["name"],
        "overall_confidence": overall_confidence,
        "semantic_matches": semantic_evidence,
        "new_skills": new_skills if new_skills else old_skills,
        "years_experience": new_exp,
        "message": "Evidence updated." if has_changes else "No material changes detected. The candidate evidence and score remain unchanged."
    }


@app.get("/candidate/{candidate_id}/reanalysis-history")
def get_candidate_reanalysis_history(candidate_id: str):
    """Returns the immutable history of all AI re-analyses performed on a candidate."""
    conn = get_conn()
    rows = repositories.feedback.list_reanalysis(conn, default_org_context(), candidate_id)
    conn.close()

    history = []
    for r in rows:
        history.append({
            "id": r["id"],
            "candidate_id": r["candidate_id"],
            "previous_score_pct": int(round(r["previous_score"] * 100)),
            "new_score_pct": int(round(r["new_score"] * 100)),
            "score_delta": r["score_delta"],
            "material_changes": json.loads(r["material_changes"]) if r["material_changes"] else [],
            "model_used": r["model_used"],
            "created_at": r["created_at"]
        })
    return {"candidate_id": candidate_id, "history": history, "total_reanalyses": len(history)}


@app.get("/job/{job_id}/assessment")
def get_job_assessment(job_id: str):
    """Returns the role-specific assessment questions for a specific job opening."""
    conn = get_conn()
    job = find_job_row(conn, job_id)
    conn.close()
    
    req_skills = json.loads(job["required_skills"]) if job and job["required_skills"] else ["Python", "React", "SQL", "System Design"]
    questions = public_questions(generate_assessment_for_jd(req_skills))
    
    return {
        "job_id": job_id,
        "job_title": job["title"] if job else "Senior Full-Stack Engineer",
        "total_questions": len(questions),
        "questions": questions
    }



# How many of the best-ranked candidates GlassBox recommends advancing.
def match_tier(score: float) -> str:
    return "Strong Match" if score >= 0.85 else "Good Match" if score >= 0.70 else "Potential Match"


RECOMMENDED_TOP = 8
# Scores this near the cut-off get no recommendation: applicants can even be tied
# across it, and disagreeing with a coin toss says nothing about anyone.
CLOSE_CALL_MARGIN = 0.02
NO_RECOMMENDATION = "Too close to call: no recommendation made"


def close_call_ids(ranked) -> set:
    """Candidates too near the cut-off to recommend for or against. Empty without a cut-off."""
    if len(ranked) <= RECOMMENDED_TOP:
        return set()
    cutoff = (ranked[RECOMMENDED_TOP - 1]["final_score"] + ranked[RECOMMENDED_TOP]["final_score"]) / 2
    return {r["candidate_id"] for r in ranked if abs(r["final_score"] - cutoff) <= CLOSE_CALL_MARGIN + 1e-9}


def decision_facts(candidate_id: str) -> Dict[str, Any]:
    """What was true about a candidate when a decision was made.

    Worked out from the database and the real ranking. If the browser supplied
    any of it, false values could skew the Override Auditor's bias test.
    """
    conn = get_conn()
    ctx = default_org_context()
    row = repositories.candidates.get_candidate(conn, ctx, candidate_id)
    if not row:
        conn.close()
        raise HTTPException(404, f"Candidate {candidate_id} not found.")
    job = find_job_row(conn, row["job_id"])
    identity = repositories.candidates.get_candidate_identity(conn, ctx, candidate_id)
    conn.close()
    jd = load_jd_for_job(row["job_id"])
    if not jd:
        raise HTTPException(409, "This role has no requirements to rank candidates against.")
    ranked = rank_candidates(load_candidates_from_db(row["job_id"]), jd, load_evaluation_criteria())
    rank = next(r["rank"] for r in ranked if r["candidate_id"] == candidate_id)
    return {
        "job_id": job["id"] if job else row["job_id"],
        "ai_rank": rank,
        "ai_recommended": rank <= RECOMMENDED_TOP,
        "close_call": candidate_id in close_call_ids(ranked),
        "proxy_group": "has_gap" if identity and identity["employment_gap_months"] else "no_gap",
        "revealed_at_decision": bool(identity and identity["identity_revealed"]),
    }


@app.get("/rank")
@app.get("/rank/{job_id}")
@app.post("/rank")
def rank(job_id: Optional[str] = None):
    """
    Ranks candidates strictly using deterministic multi-source scoring:
    Resume (50%) + Assessment Evidence (30%) + Experience (20%).
    Provides blind-ready display labels, masks identity attributes,
    evaluates evidence consistency, and flags close matches.
    Accepts optional job_id query param to rank against a specific job opening.
    """
    # If job_id provided, load JD from job_openings table
    row = None
    if job_id:
        conn = get_conn()
        row = find_job_row(conn, job_id)
        conn.close()
        if row:
            jd = JobDescription(
                title=row["title"],
                required_skills=json.loads(row["required_skills"]),
                min_experience=float(row["min_experience"]),
            )
        else:
            jd = load_jd_from_db()
    else:
        jd = load_jd_from_db()

    # Rank only this role's applicants. Previously every role ranked every
    # candidate in the database against its own requirements.
    candidates = load_candidates_from_db(row["id"] if row else None)
    criteria = load_evaluation_criteria()

    if not candidates:
        default_jd = jd or JobDescription(
            title="Senior Full-Stack AI/Python Engineer",
            required_skills=["Python", "React", "SQL", "FastAPI", "Cloud/AWS"],
            min_experience=4.0
        )
        return {
            "job_title": default_jd.title,
            "required_skills": default_jd.required_skills,
            "min_experience": default_jd.min_experience,
            "criteria": {
                "weight_resume": criteria.weight_resume,
                "weight_assessment": criteria.weight_assessment,
                "weight_experience": criteria.weight_experience,
                "is_locked": criteria.is_locked
            },
            "total_candidates": 0,
            "results": [],
            "scoring_rule": "final_score = 0.50 * resume_skills + 0.30 * assessment_evidence + 0.20 * experience",
            "blind_screening_active": True,
        }

    if not jd:
        jd = JobDescription(
            title="Senior Full-Stack AI/Python Engineer",
            required_skills=["Python", "React", "SQL", "FastAPI", "Cloud/AWS"],
            min_experience=4.0
        )

    ranked_results = rank_candidates(candidates, jd, criteria)
    cand_records = load_candidate_records_dict()
    conn = get_conn()
    ctx = default_org_context()
    identities = {r["candidate_id"]: repositories.candidates.get_candidate_identity(conn, ctx, r["candidate_id"])
                  for r in ranked_results}
    conn.close()

    enriched = []
    for r in ranked_results:
        rec = cand_records.get(r["candidate_id"], {})
        evidence = rec.get("evidence_snippets", [])

        # Compute local AI semantic evidence strictly from qualifications (zero identity)
        # Merit-only payload (explicit allowlist). Protected attributes live in
        # a separate table and can never enter semantic matching or scoring.
        merit = build_ai_candidate_payload(rec)
        quals = {
            "skills": [{"name": s, "evidence": next((e for e in merit["projects"] if s.lower() in e.lower()), f"Proficiency in {s}")} for s in merit["skills"]],
            "experience_years": merit["experience"],
            "projects": [{"summary": sn} for sn in merit["projects"]]
        }
        match_result = match_candidate_against_job(quals, jd.required_skills, jd.min_experience)
        cid_num = r['candidate_id'].replace('C', '')
        blind_label = f"Candidate #{cid_num}"

        # Check if candidate has been explicitly revealed in audit vault
        audit_row = identities[r["candidate_id"]]
        is_revealed = bool(audit_row["identity_revealed"]) if audit_row else False
        revealed_name = audit_row["name"] if (audit_row and is_revealed) else None

        # STRICT SANITIZATION: ZERO IDENTITY / PII FIELDS IN BLIND RANKING
        cand_payload = {
            "rank": r["rank"],
            "candidate_id": r["candidate_id"],
            "display_id": blind_label,
            "blind_label": blind_label,
            
            # Multi-Source Decision Features (engine.py deterministic scoring)
            "final_score": r["final_score"],
            "skill_score": r["skill_score"],
            "assessment_score": r["assessment_score"],
            "exp_score": r["exp_score"],
            "matched_skills": r["matched_skills"],
            "missing_skills": r["missing_skills"],
            "skills": rec.get("skills", []),
            "years_experience": rec.get("years_experience", 0.0),
            "evidence_snippets": evidence,

            # AI Semantic Evidence & Confidence
            "semantic_matches": match_result["semantic_evidence"],
            "ai_confidence": match_result["overall_confidence"],
            "ai_model": match_result["ai_model_used"],

            # Evidence Consistency & Close Match Signals
            "consistency": r["consistency"],
            "is_close_match": r.get("is_close_match", False),
            "close_match_with": r.get("close_match_with"),

            # Input-quality flag (display only; not a scoring input).
            "parsing_integrity_status": rec.get("parsing_integrity_status", "OK"),
            "parsing_integrity_reasons": rec.get("parsing_integrity_reasons", []),
            "ai_recommended": r["rank"] <= RECOMMENDED_TOP,
            "match_tier": match_tier(r["final_score"]),
            "identity_revealed": is_revealed
        }
        if is_revealed and revealed_name and access.allowed(access.IDENTITY):
            cand_payload["revealed_name"] = revealed_name

        enriched.append(cand_payload)

    return {
        "job_title": jd.title,
        # Only report a job code for a job that actually exists; never guess one.
        "job_code": row["job_code"] if row else None,
        "required_skills": jd.required_skills,
        "min_experience": jd.min_experience,
        "criteria": {
            "weight_resume": criteria.weight_resume,
            "weight_assessment": criteria.weight_assessment,
            "weight_experience": criteria.weight_experience,
            "is_locked": criteria.is_locked
        },
        "total_candidates": len(candidates),
        "results": enriched,
        "scoring_rule": "final_score = 0.50 * resume_skills + 0.30 * assessment_evidence + 0.20 * experience",
        "blind_screening_active": True,
    }




@app.get("/candidate/{candidate_id}/identity")
def get_candidate_identity(candidate_id: str, request: Request):
    """
    Authorized identity read. Requires the candidate to have been revealed.

    This endpoint used to return the vault row unconditionally, relying on the
    docstring's claim that it is "only called when the recruiter triggers Reveal
    Identity" -- a UI convention, not a control. /rank already refuses to emit a
    name unless identity_revealed is set, so one path enforced the blind-screening
    gate and this one did not. Both gates now apply here:

      * the same identity_revealed check /rank uses, so an unrevealed candidate
        never yields PII through this route; and
      * the interim privileged-operation guard, so an already-revealed candidate's
        PII is not readable by an arbitrary remote caller either.

    Neither gate changes candidate data, the meaning of identity_revealed, or the
    reveal workflow itself.
    """
    security.require_preauth_privilege(request, security.OP_READ_IDENTITY)
    conn = get_conn()
    row = repositories.candidates.get_candidate_identity(conn, default_org_context(), candidate_id)
    conn.close()
    if not row:
        raise HTTPException(404, f"Candidate {candidate_id} not found in secure audit vault.")
    if not bool(row["identity_revealed"]):
        # Blind screening is the product's governance promise: no identity before
        # an explicit, audited reveal. Deliberately no PII in the message.
        raise HTTPException(
            status_code=403,
            detail=(f"Candidate {candidate_id} has not been revealed. Identity is withheld "
                    "while blind screening is in effect."),
        )
    return {
        "candidate_id": candidate_id,
        "name": row["name"],
        "email": row["email"],
        "phone": row["phone"],
        "location": row["location"],
        "college": row["college"],
        "identity_revealed": bool(row["identity_revealed"])
    }


# ---------------------------------------------------------------------------
# AUDIT REPORT EXPORT
#
# Compiles the audit trail that currently lives across candidate_timeline,
# override_events, verification_requests / verification_audit_events,
# candidate_selection and candidate_audit into one report, and renders it as
# PDF or CSV.
#
# Read-and-format only: ranking numbers come from rank(), the disparity test
# comes from engine.override_bias_test(). Nothing here computes a new score,
# a new ranking, or a new statistic.
#
# Wording: the LinkedIn step reports "Confirmed" / "Not confirmed", never
# "Verified", matching the convention used in the verification UI.
# ---------------------------------------------------------------------------

AUDIT_REPORT_DISCLAIMER = (
    "This report contains audit signals for human review. Statistical disparities "
    "and evidence flags are not proof of discrimination or misconduct."
)


def _json_safe(value):
    """Recursively convert numpy scalars/arrays to plain Python types."""
    if isinstance(value, dict):
        return {k: _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(v) for v in value]
    item = getattr(value, "item", None)
    if callable(item) and hasattr(value, "dtype"):
        try:
            return value.item()
        except Exception:
            return str(value)
    return value


def _compile_audit_report(job_id: str) -> Dict[str, Any]:
    """Gather every audit-relevant record for one job into a single structure."""
    # Ranking numbers are reused wholesale -- never recomputed here.
    ranking = rank(job_id=job_id)
    results = ranking.get("results") or []

    conn = get_conn()
    ctx = default_org_context()

    # Resolve the job's canonical id so the per-job tables can be filtered.
    j_row = find_job_row(conn, job_id)
    resolved_job_id = j_row["id"] if j_row else job_id

    timeline_rows = repositories.timeline.list_all(conn, ctx)
    override_rows = repositories.overrides.list_events_for_job_ordered_by_time(
        conn, ctx, resolved_job_id)
    selection_rows = repositories.selections.list_selections(conn, ctx, resolved_job_id, order="natural")
    vreq_rows = repositories.verification.list_for_job(conn, ctx, resolved_job_id)
    audit_rows = repositories.candidates.list_identities(conn, ctx)
    ledger_state = repositories.ledger.verify(conn, ctx)

    vreq_by_candidate = {r["candidate_id"]: r for r in vreq_rows}
    vevents_by_request = {}
    for vr in vreq_rows:
        vevents_by_request[vr["id"]] = conn.execute(
            "SELECT * FROM verification_audit_events WHERE verification_request_id = ? "
            "ORDER BY datetime(timestamp) ASC, id ASC",
            (vr["id"],)
        ).fetchall()
    linkedin_by_request = {
        vr["id"]: conn.execute(
            "SELECT * FROM linkedin_verifications WHERE verification_request_id = ?", (vr["id"],)
        ).fetchone()
        for vr in vreq_rows
    }
    conn.close()

    timeline_by_candidate = {}
    for t in timeline_rows:
        timeline_by_candidate.setdefault(t["candidate_id"], []).append(t)

    overrides_by_candidate = {}
    latest_ids = {}
    for o in override_rows:
        latest_ids[o["candidate_id"]] = max(o["row_id"], latest_ids.get(o["candidate_id"], 0))
    latest_ids = set(latest_ids.values())
    for o in override_rows:
        overrides_by_candidate.setdefault(o["candidate_id"], []).append(o)

    selection_by_candidate = {r["candidate_id"]: r for r in selection_rows}
    revealed_flag = {r["candidate_id"]: bool(r["identity_revealed"]) for r in audit_rows}

    candidates = []
    for r in results:
        cid = r.get("candidate_id")

        timeline = [
            {
                "step_name": t["step_name"],
                "status": t["status"],
                "description": t["description"],
                "created_at": t["created_at"],
                "actor": t["actor"] or "Not recorded",
            }
            for t in timeline_by_candidate.get(cid, [])
        ]

        overrides = [
            {
                "ai_rank": o["ai_rank"],
                "ai_recommended": bool(o["ai_recommended"]),
                "recruiter_decision": bool(o["recruiter_decision"]),
                "proxy_group": o["proxy_group"],
                "reason": o["reason"] or "",
                "revealed_at_decision": bool(o["revealed_at_decision"]),
                "created_at": o["created_at"],
                # An override is a recruiter decision that departs from the recommendation.
                "is_override": not o["close_call"] and bool(o["ai_recommended"]) != bool(o["recruiter_decision"]),
                "close_call": bool(o["close_call"]),
                "replaced": o["row_id"] not in latest_ids and not o["withdrawn"],
                "withdrawn": bool(o["withdrawn"]),
            }
            for o in overrides_by_candidate.get(cid, [])
        ]

        vreq = vreq_by_candidate.get(cid)
        if vreq:
            li = linkedin_by_request.get(vreq["id"])
            # DB value stays 'Verified'; the label shown is "Confirmed".
            li_confirmed = bool(li and li["identity_status"] == "Verified")
            verification = {
                "requested": True,
                "status": vreq["status"],
                "consent_status": vreq["consent_status"],
                "consent_timestamp": vreq["consent_timestamp"],
                "linkedin_signin": "Confirmed" if li_confirmed else "Not confirmed",
                "events": [
                    {
                        "event_type": e["event_type"],
                        "actor": e["actor"],
                        "timestamp": e["timestamp"],
                    }
                    for e in vevents_by_request.get(vreq["id"], [])
                ],
            }
        else:
            verification = {
                "requested": False,
                "status": "Not Requested",
                "consent_status": "Not Requested",
                "consent_timestamp": None,
                "linkedin_signin": "Not confirmed",
                "events": [],
            }

        # Reveal timing: prefer the selection row, else look for the timeline event.
        sel = selection_by_candidate.get(cid)
        revealed_at = sel["identity_revealed_at"] if sel else None
        if not revealed_at:
            for t in timeline_by_candidate.get(cid, []):
                if "reveal" in (t["step_name"] or "").lower():
                    revealed_at = t["created_at"]
                    break

        candidates.append({
            "candidate_id": cid,
            "blind_label": r.get("blind_label"),
            "rank": r.get("rank"),
            "final_score": r.get("final_score"),
            "matched_skills": r.get("matched_skills") or [],
            "missing_skills": r.get("missing_skills") or [],
            "identity_revealed": revealed_flag.get(cid, False),
            "identity_revealed_at": revealed_at,
            "final_decision": (sel["final_decision"] if sel else None),
            "selection_status": (sel["status"] if sel else None),
            "timeline": timeline,
            "overrides": overrides,
            "verification": verification,
        })

    # --- job-level summary --------------------------------------------------
    latest_rows = [o for o in override_rows if o["row_id"] in latest_ids]
    counted_rows = [o for o in latest_rows if not o["close_call"]]
    override_count = sum(
        1 for o in counted_rows if bool(o["ai_recommended"]) != bool(o["recruiter_decision"])
    )

    # Reuse engine.override_bias_test() -- the statistics are not reimplemented.
    group_counts = {}
    for o in counted_rows:
        if o["proxy_group"]:
            group_counts[o["proxy_group"]] = group_counts.get(o["proxy_group"], 0) + 1

    bias_test = None
    if len(group_counts) >= 2:
        top_two = sorted(group_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:2]
        events = [
            OverrideEvent(
                candidate_id=o["candidate_id"],
                ai_rank=o["ai_rank"],
                ai_recommended=bool(o["ai_recommended"]),
                recruiter_decision=bool(o["recruiter_decision"]),
                proxy_group=o["proxy_group"],
                reason=o["reason"] or "",
                revealed_at_decision=bool(o["revealed_at_decision"]),
            )
            for o in counted_rows
        ]
        try:
            # scipy returns numpy scalars (e.g. numpy.bool_ for is_significant),
            # which FastAPI's JSON encoder rejects. Coerce to plain Python types
            # for the report payload; override_bias_test() itself is untouched.
            bias_test = _json_safe(override_bias_test(events, top_two[0][0], top_two[1][0]))
        except Exception as e:
            bias_test = None

    return {
        "job_id": job_id,
        "resolved_job_id": resolved_job_id,
        "job_title": ranking.get("job_title"),
        "job_code": ranking.get("job_code"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "audit_ledger": {k: ledger_state[k] for k in ("intact", "entries", "head", "problems")},
        "disclaimer": AUDIT_REPORT_DISCLAIMER,
        "summary": {
            "total_candidates": len(candidates),
            "total_override_events": len(override_rows),
            "overrides_occurred": override_count,
            "close_calls": len(latest_rows) - len(counted_rows),
            "replaced_decisions": len(override_rows) - len(latest_rows) - sum(o["withdrawn"] for o in override_rows),
            "withdrawn_decisions": sum(o["withdrawn"] for o in override_rows),
            "identities_revealed": sum(1 for c in candidates if c["identity_revealed"]),
            "verifications_requested": sum(1 for c in candidates if c["verification"]["requested"]),
            "linkedin_confirmed": sum(
                1 for c in candidates if c["verification"]["linkedin_signin"] == "Confirmed"
            ),
            "proxy_groups_observed": sorted(group_counts.keys()),
        },
        "bias_test": bias_test,
        "candidates": candidates,
    }


def _audit_report_csv(report: Dict[str, Any]) -> str:
    """Quick-scan view: one row per candidate with flattened key fields."""
    buf = io.StringIO()
    # QUOTE_ALL so free-text reasons containing commas/newlines stay in one field.
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL, lineterminator="\n")

    writer.writerow([
        "candidate_id", "blind_label", "rank", "final_score",
        "matched_skills", "missing_skills",
        "override_occurred", "override_count", "proxy_group", "override_reason",
        "verification_status", "consent_status", "linkedin_signin",
        "identity_revealed", "identity_revealed_at",
        "final_decision", "timeline_event_count",
    ])

    for c in report["candidates"]:
        overrides = c["overrides"]
        occurred = any(o["is_override"] for o in overrides)
        writer.writerow([
            c["candidate_id"],
            c["blind_label"],
            c["rank"],
            c["final_score"],
            "; ".join(c["matched_skills"]),
            "; ".join(c["missing_skills"]),
            "Y" if occurred else "N",
            len(overrides),
            "; ".join(sorted({o["proxy_group"] for o in overrides if o["proxy_group"]})),
            " | ".join(o["reason"] for o in overrides if o["reason"]),
            c["verification"]["status"],
            c["verification"]["consent_status"],
            c["verification"]["linkedin_signin"],
            "Y" if c["identity_revealed"] else "N",
            c["identity_revealed_at"] or "",
            c["final_decision"] or "",
            len(c["timeline"]),
        ])

    return buf.getvalue()


def _audit_report_html(report: Dict[str, Any]) -> str:
    """Build the report as HTML for pymupdf's Story renderer.

    Every interpolated value is HTML-escaped: descriptions and override reasons
    are recruiter-entered free text and must not be able to inject markup.
    """
    e = lambda v: html_escape(str(v if v is not None else ""), quote=True)
    summary = report["summary"]

    parts = ["""<style>
      body { font-family: sans-serif; color: #172033; }
      h1 { font-size: 20pt; margin-bottom: 2pt; }
      h2 { font-size: 13pt; color: #312E81; margin-top: 14pt; margin-bottom: 3pt; }
      h3 { font-size: 11pt; margin-top: 9pt; margin-bottom: 2pt; }
      p, td, th, li { font-size: 8.5pt; line-height: 1.35; }
      .muted { color: #667085; }
      .disclaimer { background-color: #F8EDE4; color: #9C5821; padding: 6pt; }
      table { width: 100%; border-collapse: collapse; margin-top: 3pt; }
      th { background-color: #F6F8FC; color: #667085; text-align: left; padding: 3pt; }
      td { padding: 3pt; border-bottom: 1px solid #E4E7EC; vertical-align: top; }
    </style>"""]

    # --- cover --------------------------------------------------------------
    parts.append("<h1>GlassBox Audit Report</h1>")
    parts.append(
        f'<p class="muted">{e(report["job_title"])}'
        f'{" &bull; " + e(report["job_code"]) if report.get("job_code") else ""}'
        f' &bull; Job ID {e(report["job_id"])}</p>'
    )
    parts.append(f'<p class="muted">Generated {e(report["generated_at"])} (UTC)</p>')
    parts.append(f'<p class="disclaimer"><b>Disclaimer:</b> {e(report["disclaimer"])}</p>')

    # --- summary ------------------------------------------------------------
    parts.append("<h2>Summary</h2><table>")
    parts.append("<tr><th>Metric</th><th>Value</th></tr>")
    for label, key in [
        ("Total candidates", "total_candidates"),
        ("Override events recorded", "total_override_events"),
        ("Overrides (decision differed from recommendation)", "overrides_occurred"),
        ("Too close to call (not counted as overrides)", "close_calls"),
        ("Replaced by a later decision (not counted)", "replaced_decisions"),
        ("Undone by deselecting (not counted)", "withdrawn_decisions"),
        ("Identities revealed", "identities_revealed"),
        ("Verifications requested", "verifications_requested"),
        ("LinkedIn sign-in confirmed", "linkedin_confirmed"),
    ]:
        parts.append(f"<tr><td>{e(label)}</td><td>{e(summary[key])}</td></tr>")
    parts.append(
        f'<tr><td>Proxy groups observed</td><td>{e(", ".join(summary["proxy_groups_observed"]) or "None")}</td></tr>'
    )
    parts.append("</table>")

    # --- disparity test -----------------------------------------------------
    parts.append("<h2>Override Disparity Test</h2>")
    bt = report.get("bias_test")
    if not bt:
        parts.append(
            '<p class="muted">Not run: fewer than two proxy groups with recorded override '
            "events. Never interpret the absence of data as evidence of fairness.</p>"
        )
    else:
        parts.append("<table>")
        parts.append(f'<tr><th>Comparison</th><td>{e(bt.get("group_a"))} vs {e(bt.get("group_b"))}</td></tr>')
        parts.append(f'<tr><th>Flag</th><td>{e(bt.get("flag"))}</td></tr>')
        pv = bt.get("p_value")
        parts.append(f'<tr><th>p-value</th><td>{e(pv) if pv is not None else "Not available (insufficient sample)"}</td></tr>')
        parts.append("</table>")
        parts.append(f'<p>{e(bt.get("interpretation"))}</p>')

    # --- per candidate ------------------------------------------------------
    parts.append("<h2>Candidate Audit Trail</h2>")
    for c in report["candidates"]:
        score = c["final_score"]
        score_txt = f"{round(float(score) * 100, 1)}%" if isinstance(score, (int, float)) else "n/a"
        parts.append(
            f'<h3>#{e(c["rank"])} &bull; {e(c["blind_label"])} '
            f'<span class="muted">({e(c["candidate_id"])})</span></h3>'
        )
        parts.append(
            f'<p class="muted">Score {e(score_txt)} &bull; '
            f'Identity revealed: {"Yes" if c["identity_revealed"] else "No"}'
            f'{" (" + e(c["identity_revealed_at"]) + ")" if c["identity_revealed"] and c["identity_revealed_at"] else ""}'
            f' &bull; Verification: {e(c["verification"]["status"])} &bull; '
            f'Consent: {e(c["verification"]["consent_status"])} &bull; '
            f'LinkedIn sign-in: {e(c["verification"]["linkedin_signin"])}</p>'
        )
        if c["matched_skills"] or c["missing_skills"]:
            parts.append(
                f'<p><b>Matched:</b> {e(", ".join(c["matched_skills"]) or "None")}<br/>'
                f'<b>Missing:</b> {e(", ".join(c["missing_skills"]) or "None")}</p>'
            )

        if c["overrides"]:
            parts.append("<table><tr><th>When</th><th>Recommended</th><th>Recruiter</th><th>Proxy group</th><th>Reason</th></tr>")
            for o in c["overrides"]:
                parts.append(
                    f'<tr><td>{e(o["created_at"])}</td>'
                    f'<td>{"Too close to call" if o["close_call"] else "Advance" if o["ai_recommended"] else "Do not advance"}</td>'
                    f'<td>{"Advance" if o["recruiter_decision"] else "Do not advance"}'
                    f'{" (override)" if o["is_override"] else ""}{" (replaced later)" if o["replaced"] else ""}{" (undone)" if o["withdrawn"] else ""}</td>'
                    f'<td>{e(o["proxy_group"])}</td><td>{e(o["reason"])}</td></tr>'
                )
            parts.append("</table>")

        if c["timeline"]:
            parts.append("<table><tr><th>When</th><th>Step</th><th>By</th><th>Status</th><th>Detail</th></tr>")
            for t in c["timeline"]:
                parts.append(
                    f'<tr><td>{e(t["created_at"])}</td><td>{e(t["step_name"])}</td><td>{e(t["actor"])}</td>'
                    f'<td>{e(t["status"])}</td><td>{e(t["description"])}</td></tr>'
                )
            parts.append("</table>")
        else:
            parts.append('<p class="muted">No timeline events recorded.</p>')

        if c["verification"]["events"]:
            parts.append("<table><tr><th>When</th><th>Verification event</th><th>Actor</th></tr>")
            for v in c["verification"]["events"]:
                parts.append(
                    f'<tr><td>{e(v["timestamp"])}</td><td>{e(v["event_type"])}</td><td>{e(v["actor"])}</td></tr>'
                )
            parts.append("</table>")

    ledger = report["audit_ledger"]
    if ledger["head"]:
        parts.append(
            f'<h2>Audit ledger</h2><p>{ledger["entries"]} entries. '
            f'{"Chain intact." if ledger["intact"] else "PROBLEMS FOUND: " + str(len(ledger["problems"]))}</p>'
            f'<p>Entry {ledger["head"]["seq"]}: {e(ledger["head"]["hash"])}</p>'
            '<p class="muted">Keep this value. Checking it later against the live ledger '
            'shows whether the record was rebuilt or cut short.</p>')
    parts.append(f'<p class="muted">{e(report["disclaimer"])}</p>')
    return "".join(parts)


def _audit_report_pdf(report: Dict[str, Any]) -> bytes:
    """Render the report HTML to a paginated PDF using pymupdf's Story API.

    pymupdf is already a project dependency (resume parsing), so no additional
    PDF library is introduced.
    """
    html = _audit_report_html(report)
    buf = io.BytesIO()
    writer = pymupdf.DocumentWriter(buf)
    page_rect = pymupdf.paper_rect("letter")
    content_rect = page_rect + (56, 56, -56, -56)

    story = pymupdf.Story(html=html)
    more = 1
    guard = 0
    while more and guard < 500:  # hard stop; a malformed story must not spin forever
        device = writer.begin_page(page_rect)
        more, _ = story.place(content_rect)
        story.draw(device)
        writer.end_page()
        guard += 1
    writer.close()
    return buf.getvalue()


@app.get("/job/{job_id}/audit-report")
def audit_report(job_id: str, format: str = "pdf"):
    """
    Single compiled audit report for one job, as PDF (default) or CSV.

    Read-and-format only. Ranking values come from rank(); the disparity test
    comes from engine.override_bias_test(). No scoring or statistics here.
    """
    fmt = (format or "pdf").strip().lower()
    if fmt not in ("pdf", "csv"):
        raise HTTPException(status_code=400, detail="format must be 'pdf' or 'csv'.")

    report = _compile_audit_report(job_id)

    # Filename-safe job id, so a job_code with slashes can't break the header.
    safe_job = re.sub(r"[^A-Za-z0-9_.-]", "-", str(job_id)) or "job"
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filename = f"glassbox-audit-{safe_job}-{stamp}.{fmt}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}

    if fmt == "csv":
        payload = _audit_report_csv(report).encode("utf-8-sig")  # BOM so Excel reads UTF-8
        return StreamingResponse(
            io.BytesIO(payload), media_type="text/csv; charset=utf-8", headers=headers
        )

    payload = _audit_report_pdf(report)
    return StreamingResponse(
        io.BytesIO(payload), media_type="application/pdf", headers=headers
    )


@app.get("/job/{job_id}/audit-report/preview")
def audit_report_preview(job_id: str):
    """JSON form of the same compiled report -- useful for debugging the export."""
    return _compile_audit_report(job_id)


@app.get("/job/{job_id}/semantic-heatmap")
def semantic_match_heatmap(job_id: str):
    """
    Semantic Match Heatmap: every ranked candidate x every required skill.

    Reuses rank() for both the job's required_skills and the candidate set, so
    ranking logic lives in exactly one place. Per candidate it makes a single
    call to compute_detailed_semantic_evidence_matches() with the same argument
    pattern as the existing per-candidate call sites.

    Cost note: this is N candidates x M requirements. nlp_matcher already caches
    requirement-side embeddings in its module-level _EMBED_CACHE via
    get_cached_embedding(), and because every candidate is evaluated against the
    SAME required_skills list, those M query embeddings are computed once for the
    whole matrix and reused for candidates 2..N. No new cache is introduced.

    Identity stays masked: only candidate_id and blind_label are returned, never
    name/email/PII, consistent with the rest of the blind-screening flow.
    """
    # Reuse the ranking endpoint's own computation (job resolution, JD fallback,
    # candidate loading, blind labelling) rather than duplicating any of it.
    ranking = rank(job_id=job_id)

    required_skills = ranking.get("required_skills") or []
    results = ranking.get("results") or []

    base = {
        "job_id": job_id,
        "job_title": ranking.get("job_title"),
        "job_code": ranking.get("job_code"),
        "required_skills": required_skills,
        "candidate_count": len(results),
        "requirement_count": len(required_skills),
    }

    if not required_skills or not results:
        return {
            **base,
            "candidates": [],
            "message": (
                "No required skills are defined for this job."
                if not required_skills
                else "No candidates have been ranked for this job yet."
            ),
        }

    # One query for the evidence inputs; rank() does not carry raw_resume_text.
    conn = get_conn()
    ctx = default_org_context()
    rows = {
        r["id"]: r
        for r in repositories.candidates.list_merit_rows(
            conn, ctx, "id, skills, evidence_snippets, raw_resume_text")
    }
    conn.close()

    candidates = []
    for r in results:
        cid = r.get("candidate_id")
        row = rows.get(cid)

        if row:
            skills = json.loads(row["skills"]) if row["skills"] else []
            evidence = json.loads(row["evidence_snippets"]) if row["evidence_snippets"] else []
            raw_text = row["raw_resume_text"] or "" if "raw_resume_text" in row.keys() else ""
        else:
            skills = r.get("skills") or []
            evidence = r.get("evidence_snippets") or []
            raw_text = ""

        try:
            details = compute_detailed_semantic_evidence_matches(
                required_skills=required_skills,
                candidate_skills=skills,
                candidate_evidence_snippets=evidence,
                candidate_raw_text=raw_text,
            )
        except Exception as e:
            # One candidate failing must not collapse the whole matrix.
            details = []

        by_requirement = {d.get("requirement"): d for d in details}

        cells = []
        for skill in required_skills:
            d = by_requirement.get(skill)
            if d:
                cells.append({
                    "requirement": skill,
                    "state": d.get("state") or "UNCLEAR",
                    "confidence": round(float(d.get("confidence") or 0.0), 3),
                    "reason": d.get("reason") or "",
                    "candidate_evidence": d.get("candidate_evidence") or "",
                    "matched_subskills": d.get("matched_subskills") or [],
                })
            else:
                cells.append({
                    "requirement": skill,
                    "state": "UNCLEAR",
                    "confidence": 0.0,
                    "reason": "No semantic evaluation was returned for this requirement.",
                    "candidate_evidence": "",
                    "matched_subskills": [],
                })

        candidates.append({
            "candidate_id": cid,
            # Blind label only -- no name/email, even for revealed candidates.
            "blind_label": r.get("blind_label") or f"Candidate #{str(cid).replace('C', '')}",
            "rank": r.get("rank"),
            "cells": cells,
            "summary": {
                "matched": sum(1 for c in cells if c["state"] == "MATCHED"),
                "partial": sum(1 for c in cells if c["state"] == "PARTIAL"),
                "unclear": sum(1 for c in cells if c["state"] == "UNCLEAR"),
                "missing": sum(1 for c in cells if c["state"] == "MISSING"),
            },
        })

    return {**base, "candidates": candidates}


@app.post("/candidate/{candidate_id}/reveal")
def reveal_candidate_identity(candidate_id: str, request: Request):
    """Controlled Identity Reveal with Timeline logging.

    Guarded because flipping the blind-screening flag is a governance decision
    with no identifiable owner yet: without this, any anonymous caller could
    reveal a candidate and then read their PII. Gating the read alone would have
    been pointless while the write stayed open.
    """
    security.require_preauth_privilege(request, security.OP_REVEAL_IDENTITY)
    conn = get_conn()
    ctx = default_org_context()
    if not repositories.candidates.candidate_exists(conn, ctx, candidate_id):
        conn.close()
        raise HTTPException(404, f"Candidate {candidate_id} not found")
    repositories.candidates.reveal_identity(conn, ctx, candidate_id)
    
    # Log timeline event
    repositories.timeline.log_event(
        conn, ctx, candidate_id, "Identity Revealed", "Audited", "Recruiter unmasked candidate identity for later-stage follow-up.")
    conn.commit()

    row = repositories.candidates.get_candidate_identity(conn, default_org_context(), candidate_id)
    conn.close()

    if not row:
        raise HTTPException(404, f"Candidate {candidate_id} not found")

    return {
        "status": "revealed",
        "candidate_id": candidate_id,
        "name": row["name"],
        "email": row["email"],
        "phone": row["phone"],
        "location": row["location"],
        "college": row["college"],
        "identity_revealed": True,
    }


@app.post("/candidate/{candidate_id}/private-link")
def issue_private_link(candidate_id: str, request: Request):
    """A new link for a candidate who lost theirs, or who never had one.

    It replaces the old link and is recorded, because whoever holds it can act as
    the candidate.
    """
    security.require_preauth_privilege(request, security.OP_ISSUE_LINK)
    conn = get_conn()
    ctx = default_org_context()
    if not repositories.candidates.candidate_exists(conn, ctx, candidate_id):
        conn.close()
        raise HTTPException(404, f"Candidate {candidate_id} not found")
    token = passwords.new_token()
    repositories.applicants.set_link(conn, ctx, candidate_id, passwords.token_id(token))
    repositories.timeline.log_event(
        conn, ctx, candidate_id, "Private Link Issued", "Audited",
        "A new private application link was issued. Any earlier link stopped working.")
    conn.commit()
    conn.close()
    return {"candidate_id": candidate_id, "application_token": token}


@app.get("/candidate/{candidate_id}/timeline")
def get_candidate_timeline(candidate_id: str):
    """Returns the chronological decision timeline for a candidate."""
    conn = get_conn()
    ctx = default_org_context()
    rows = repositories.timeline.list_for_candidate(conn, ctx, candidate_id)
    conn.close()
    return {
        "candidate_id": candidate_id,
        "timeline": [dict(r) for r in rows]
    }


@app.get("/xray/{candidate_id}")
@app.post("/xray/{candidate_id}")
def xray(candidate_id: str):
    """Decision X-Ray (Counterfactual Proxy-Sensitivity Test)."""
    # Counterfactual rank changes are measured within the candidate's own role.
    job_ref = candidate_job_id(candidate_id)
    candidates = load_candidates_from_db(job_ref)
    jd = load_jd_for_job(job_ref)
    criteria = load_evaluation_criteria()
    if not candidates or not jd:
        raise HTTPException(400, "Database is empty. Please seed candidates first.")

    target = next((c for c in candidates if c.id == candidate_id), None)
    if not target:
        raise HTTPException(404, f"Candidate {candidate_id} not found.")

    res = decision_xray(target, jd, candidates, criteria)
    res["blind_label"] = f"Candidate #{candidate_id.replace('C', '')}"

    log_timeline_event(candidate_id, "Decision X-Ray Tested", "Complete", f"Counterfactual sensitivity test executed: {res['verdict']}.")
    return res


@app.post("/override")
def log_override(event: OverrideIn):
    """Records a recruiter's decision next to what the system had recommended."""
    message = (event.applicant_message or "").strip()
    if message and len(message) < MIN_OVERRIDE_REASON:
        raise HTTPException(status_code=422, detail="Write the applicant a full sentence, or leave their message empty")
    conn = get_conn()
    ctx = default_org_context()
    try:
        saved = record_decision(conn, ctx, event.candidate_id, event.recruiter_decision, event.reason)
        if message:
            repositories.timeline.log_event(
                conn, ctx, event.candidate_id, OUTCOME_SHARED, "Advanced" if event.recruiter_decision else "Not advanced", message)
        conn.commit()
    finally:
        conn.close()
    return {"status": "logged", "candidate_id": event.candidate_id, "recruiter_decision": event.recruiter_decision, **saved}


def record_decision(conn, ctx, candidate_id: str, advance: bool, reason: Optional[str]) -> Dict[str, Any]:
    """Save one decision with what was true at the time. The caller commits."""
    facts = decision_facts(candidate_id)
    close_call = facts["close_call"]
    is_override = not close_call and advance != facts["ai_recommended"]
    reason = (reason or "").strip()
    if is_override and len(reason) < MIN_OVERRIDE_REASON:
        raise HTTPException(status_code=422, detail="Say why in your own words before going against the recommendation")
    saved_reason = reason or (NO_RECOMMENDATION if close_call else "Agreed with system recommendation")
    repositories.overrides.insert_event(
        conn, ctx, candidate_id=candidate_id, recruiter_decision=advance, reason=saved_reason, **facts)

    action = "Advanced" if advance else "Rejected"
    override_text = (f" ({NO_RECOMMENDATION})" if close_call
                     else f" (Override: {saved_reason})" if is_override else f" (Concurred with recommendation: {reason})" if reason else " (Concurred with recommendation)")
    repositories.timeline.log_event(
        conn, ctx, candidate_id, "Recruiter Decision", "Logged", f"Recruiter decision: {action}{override_text}.")
    return {"is_override": is_override, "close_call": close_call, "reason": saved_reason}


def ensure_decision(conn, ctx, candidate_id: str, advance: bool) -> None:
    """Every way of selecting or rejecting someone goes on the same record.

    Nothing is added if the latest decision already says the same. Otherwise it is
    recorded now, and refused if it goes against the recommendation unexplained.
    """
    latest = [d for d in repositories.overrides.list_latest_decisions(conn, ctx) if d["candidate_id"] == candidate_id]
    if not latest or bool(latest[-1]["recruiter_decision"]) != advance:
        record_decision(conn, ctx, candidate_id, advance, "")


@app.get("/overrides")
def list_overrides():
    """Returns the complete log of recruiter override decisions."""
    conn = get_conn()
    ctx = default_org_context()
    rows = repositories.overrides.list_events(conn, ctx, newest_first=True)
    conn.close()
    return [dict(r) for r in rows]


@app.delete("/overrides")
def clear_overrides(request: Request):
    """Clears this organization's override history for a clean demo session.

    Scoped like the other clearing endpoints: it used to delete every
    organization's override events and un-reveal every organization's
    identities in one statement.
    """
    security.require_preauth_privilege(request, security.OP_CLEAR_OVERRIDES)
    refuse_clearing_shared_demo()
    conn = get_conn()
    ctx = default_org_context()
    repositories.overrides.clear_events(conn, ctx)
    repositories.candidates.unreveal_all_identities(conn, ctx)
    conn.commit()
    conn.close()
    return {"status": "cleared"}


def _insufficient_override_audit_payload(group_a, group_b, interpretation: Optional[str] = None):
    """The canonical 'not enough data' response shape for override auditing.

    Extracted verbatim from POST /override-audit so that endpoint and the new
    /override-audit/summary emit an identical structure. The default wording is
    unchanged; callers may supply a more specific `interpretation`.
    """
    return {
        "group_a": group_a,
        "group_b": group_b,
        "flag": "INSUFFICIENT DATA",
        "insufficient_data": True,
        "p_value": None,
        "is_significant": False,
        "interpretation": interpretation or (
            "No recruiter decision events have been recorded yet. "
            "Record real recruiter decisions (agree or override) through the screening interface "
            "before running the Fisher's Exact Test. "
            "Statistical tests require observations from both comparison groups."
        ),
        "disclaimer": "Never interpret the absence of data as evidence of fairness.",
        "contingency_table": {
            "group_a_overridden": 0, "group_a_concurred": 0,
            "group_b_overridden": 0, "group_b_concurred": 0,
        },
    }


def _load_override_events() -> List[OverrideEvent]:
    """The decisions the bias test may count, as engine OverrideEvent objects.

    Only the latest decision on each person counts, or repeating one would skew the test.
    Close calls are left out: with no real recommendation there was nothing to override.
    """
    conn = get_conn()
    rows = repositories.overrides.list_latest_decisions(conn, default_org_context())
    conn.close()
    return [
        OverrideEvent(
            candidate_id=r["candidate_id"],
            ai_rank=r["ai_rank"],
            ai_recommended=bool(r["ai_recommended"]),
            recruiter_decision=bool(r["recruiter_decision"]),
            proxy_group=r["proxy_group"],
            reason=r["reason"] or "",
            revealed_at_decision=bool(r["revealed_at_decision"])
        ) for r in rows if not r["close_call"]
    ]


@app.post("/override-audit")
def override_audit(req: OverrideAuditRequest):
    """Runs Fisher's exact test on recruiter override patterns across proxy groups."""
    events = _load_override_events()

    if not events:
        return _insufficient_override_audit_payload(req.proxy_group_a, req.proxy_group_b)

    # scipy comparisons yield numpy scalars (is_significant comes back as
    # numpy.bool_), which FastAPI's JSON encoder rejects with a ValueError --
    # a 500 on every run that has enough data to compute a real p-value.
    # Coerced here at the API layer; override_bias_test() itself is unchanged.
    result = _json_safe(override_bias_test(events, req.proxy_group_a, req.proxy_group_b))

    # Convert engine-level insufficient data to structured payload (not an error)
    if result.get("flag") == "INSUFFICIENT DATA":
        result["insufficient_data"] = True
        result["p_value"] = None  # Never show p=1 as evidence of fairness
        result.pop("error", None)
    else:
        result["insufficient_data"] = False

    return result


@app.get("/identity-audit")
def identity_reveal_audit():
    """
    Identity Reveal & Decision Divergence Audit:
    Audits how many candidates were screened blindly, how many were revealed,
    and how many decisions changed after identity reveal.
    Guarantees post_reveal_overrides <= total_identities_revealed.
    """
    conn = get_conn()
    ctx = default_org_context()
    total_screened = repositories.candidates.count_candidates(conn, ctx)
    total_revealed = repositories.candidates.count_revealed_identities(conn, ctx)

    # Overrides that happened post identity reveal
    raw_post_reveal_overrides = repositories.overrides.count_events(
        conn, ctx, "close_call = 0 AND revealed_at_decision = 1 AND ai_recommended != recruiter_decision",
        latest_only=True)

    # Logical invariant enforcement: post_reveal_overrides cannot exceed total_identities_revealed
    post_reveal_overrides = min(raw_post_reveal_overrides, total_revealed)

    total_overrides_away = repositories.overrides.count_events(
        conn, ctx, "close_call = 0 AND ai_recommended = 1 AND recruiter_decision = 0", latest_only=True)

    total_events = repositories.overrides.count_events(conn, ctx, latest_only=True)
    withdrawn = repositories.overrides.count_events(conn, ctx, "withdrawn = 1")
    replaced = repositories.overrides.count_events(conn, ctx) - total_events - withdrawn
    agreements = repositories.overrides.count_events(
        conn, ctx, "close_call = 0 AND ai_recommended = recruiter_decision", latest_only=True)
    overrides_total = repositories.overrides.count_events(
        conn, ctx, "close_call = 0 AND ai_recommended != recruiter_decision", latest_only=True)
    close_calls = repositories.overrides.count_events(conn, ctx, "close_call = 1", latest_only=True)

    conn.close()

    divergence_rate = round(post_reveal_overrides / total_revealed, 3) if total_revealed > 0 else 0.0

    return {
        "total_decisions": total_events,
        "total_agreements": agreements,
        "total_overrides": overrides_total,
        "total_close_calls": close_calls,
        "total_replaced_decisions": replaced,
        "total_withdrawn_decisions": withdrawn,
        "total_screened_blind": total_screened,
        "total_identities_revealed": total_revealed,
        "post_reveal_overrides": post_reveal_overrides,
        "total_overrides_away": total_overrides_away,
        "decision_divergence_rate": divergence_rate,
        "interpretation": "Monitors whether decision divergence increases following identity exposure. Review signal, not proof of bias.",
    }


@app.get("/override-audit/summary")
def override_audit_summary():
    """
    Recruiter Bias Fingerprint: every meaningful proxy_group comparison at once.

    Discovers the proxy_group values present in override_events, runs the
    existing engine.override_bias_test() across each qualifying pair, and folds
    in identity_reveal_audit()'s divergence figures so the dashboard needs one
    request instead of many.

    Purely an aggregation layer: the statistics come from override_bias_test()
    unmodified, and each pairwise entry carries that function's own flag,
    p_value, interpretation and disclaimer verbatim.
    """
    events = _load_override_events()

    # Raw override rate per group, over ALL that group's decisions.
    group_stats: Dict[str, Dict[str, Any]] = {}
    for e in events:
        label = e.proxy_group or "(unspecified)"
        st = group_stats.setdefault(label, {
            "proxy_group": label,
            "total_decisions": 0,
            "overrides": 0,
            # Events where the system made a recommendation -- this is the
            # denominator engine.override_bias_test() actually tests on.
            "recommended_decisions": 0,
        })
        st["total_decisions"] += 1
        if bool(e.ai_recommended) != bool(e.recruiter_decision):
            st["overrides"] += 1
        if e.ai_recommended:
            st["recommended_decisions"] += 1

    for st in group_stats.values():
        st["override_rate"] = (
            round(st["overrides"] / st["total_decisions"], 3) if st["total_decisions"] else 0.0
        )

    # Qualifying groups use the SAME minimum-sample rule the engine enforces
    # (engine.override_bias_test: "at least 2 events per comparison group"),
    # counted the same way -- over recommended decisions, not all decisions.
    MIN_EVENTS_PER_GROUP = 2
    qualifying = sorted(
        g for g, st in group_stats.items() if st["recommended_decisions"] >= MIN_EVENTS_PER_GROUP
    )

    group_rates = sorted(
        group_stats.values(), key=lambda st: (-st["override_rate"], st["proxy_group"])
    )
    for st in group_rates:
        st["qualifies_for_testing"] = st["proxy_group"] in qualifying

    divergence = _json_safe(identity_reveal_audit())

    base = {
        "proxy_groups_found": sorted(group_stats.keys()),
        "qualifying_groups": qualifying,
        "minimum_events_per_group": MIN_EVENTS_PER_GROUP,
        "total_override_events": len(events),
        "group_rates": group_rates,
        "identity_reveal_divergence": divergence,
    }

    if len(qualifying) < 2:
        # Same response shape /override-audit uses, nested under the pair list
        # so the dashboard can render one consistent empty state.
        return {
            **base,
            "insufficient_data": True,
            "pairwise_results": [],
            "insufficient_data_detail": _insufficient_override_audit_payload(
                qualifying[0] if qualifying else None,
                None,
                interpretation=(
                    f"Only {len(qualifying)} proxy group has at least {MIN_EVENTS_PER_GROUP} recorded "
                    f"decisions where the system made a recommendation, so no comparison can be run. "
                    f"A meaningful Fisher's Exact Test requires multiple recorded decisions across both "
                    f"comparison groups. Never interpret the absence of data as evidence of fairness."
                ),
            ),
        }

    pairwise = []
    for i in range(len(qualifying)):
        for j in range(i + 1, len(qualifying)):
            a, b = qualifying[i], qualifying[j]
            try:
                # Same function /override-audit calls; results are not reformatted.
                # _json_safe for the same numpy.bool_ reason as the single-pair endpoint.
                result = _json_safe(override_bias_test(events, a, b))
            except Exception:
                result = _insufficient_override_audit_payload(
                    a, b, interpretation="This comparison could not be computed."
                )
            result["insufficient_data"] = result.get("flag") == "INSUFFICIENT DATA"
            if result["insufficient_data"]:
                result["p_value"] = None  # Never show p=1 as evidence of fairness
                result.pop("error", None)
            pairwise.append(result)

    # Significant comparisons first so the dashboard leads with what needs review.
    pairwise.sort(
        key=lambda r: (
            not bool(r.get("is_significant")),
            r.get("p_value") if r.get("p_value") is not None else 2.0,
            str(r.get("group_a")),
        )
    )

    return {
        **base,
        "insufficient_data": False,
        "pairs_tested": len(pairwise),
        "significant_pairs": sum(1 for r in pairwise if r.get("is_significant")),
        "pairwise_results": pairwise,
    }


@app.post("/candidates/bulk")
async def bulk_upload_candidates(
    request: Request,
    candidates_json: Optional[str] = Form(None),
    files: Optional[List[UploadFile]] = File(None),
    clear_existing: Optional[bool] = Form(False),
):
    """Bulk resume ingestion supporting JSON and local PyMuPDF extraction."""
    conn = get_conn()
    ctx = default_org_context()
    if clear_existing:
        # Only the destructive variant is guarded. Plain ingestion adds candidates
        # and is left as it was; wiping an existing pool is the privileged part.
        security.require_preauth_privilege(request, security.OP_BULK_REPLACE)
        refuse_clearing_shared_demo()
        # Clear all candidate history for this organization, not just the core
        # tables: generated IDs restart at C01, so leftovers would attach to the
        # new candidates. Job openings are kept -- candidates are uploaded
        # against them.
        try:
            repositories.demo.clear_organization_data(conn, ctx, include_jobs=False)
        except repositories.demo.DemoResetRefused as e:
            conn.close()
            raise HTTPException(status_code=409, detail=str(e))
        conn.commit()

    added_count = 0
    flagged_count = 0
    flagged_candidates = []
    next_idx = next_candidate_index(conn)

    if candidates_json:
        try:
            parsed = json.loads(candidates_json)
            if isinstance(parsed, list):
                for item in parsed:
                    if item.get("id"):
                        cid = item["id"]
                    else:
                        next_idx = max(next_idx, next_candidate_index(conn))
                        cid = f"C{next_idx:02d}"
                        next_idx += 1
                    cursor = conn.cursor()
                    repositories.candidates.create_candidate(
                        conn, ctx, cid, replace=True,
                        skills=json.dumps(item.get("skills", [])),
                        years_experience=float(item.get("years_experience", 0.0)),
                        evidence_snippets=json.dumps(item.get("evidence_snippets", [])),
                        evidence_sources=evidence_sources.record(
                            item.get("evidence_snippets", []), evidence_sources.UPLOADED),
                        assessment_score=float(item.get("assessment_score", 0.0)),
                        assessment_skill_evidence=json.dumps(item.get("assessment_skill_evidence", {})))
                    repositories.candidates.create_identity(
                        conn, ctx, cid, replace=True,
                        name=item.get("name", f"Candidate {cid}"), email=item.get("email", ""),
                        phone=item.get("phone", ""), location=item.get("location", ""),
                        college=item.get("college", "Not stated"),
                        college_tier=item.get("college_tier", "unknown"),
                        employment_gap_months=int(item.get("employment_gap_months", 0)),
                        zip_code=item.get("zip_code", "unknown"))
                    added_count += 1
                conn.commit()
        except Exception as e:
            conn.close()
            raise HTTPException(400, f"Invalid candidates JSON: {str(e)}")

    if files:
        bulk_jd = load_jd_for_job("job_001")  # where candidate_core files them
        for file in files:
            next_idx = max(next_idx, next_candidate_index(conn))
            cid = f"C{next_idx:02d}"
            next_idx += 1
            filename = file.filename or f"resume_{cid}"
            cand_name = filename.rsplit(".", 1)[0].replace("_", " ").title()

            content = await read_upload(file)
            hidden_text = ""
            try:
                extracted_text, hidden_text = resume_files.read(content, filename)
            except Exception as e:
                extracted_text = f"Error reading PDF: {e}"

            # Same pre-check as the single-upload path, before skill extraction.
            integrity = check_parsing_integrity(extracted_text, filename)

            cand_dict = extract_candidate_from_text(
                extracted_text, candidate_id=cid, candidate_name=cand_name, job_skills=bulk_jd.required_skills if bulk_jd else ())
            integrity = note_extraction_gaps(
                integrity, [w for w in [resume_files.warning(hidden_text)] if w] + cand_dict["extraction_gaps"])
            cursor = conn.cursor()
            repositories.candidates.create_candidate(
                conn, ctx, cid,
                skills=json.dumps(cand_dict["skills"]),
                years_experience=cand_dict["years_experience"],
                evidence_snippets=json.dumps(cand_dict["evidence_snippets"]),
                evidence_sources=evidence_sources.record(
                    cand_dict["evidence_snippets"], evidence_sources.TEXT_RULES, evidence_sources.RESUME),
                # Nobody uploaded in bulk has taken the assessment yet.
                assessment_score=0.0, assessment_skill_evidence="{}",
                parsing_integrity_status=integrity["status"],
                parsing_integrity_reasons=json.dumps(integrity["reasons"]),
                # Retain the extracted text so this candidate can later be
                # audited for resume-presentation stability. Nothing else
                # reads this column at rank time, so scores are unaffected.
                raw_resume_text=extracted_text)
            repositories.candidates.create_identity(
                conn, ctx, cid,
                name=cand_dict["name"], email=cand_dict["email"], phone=cand_dict["phone"],
                location=cand_dict["location"], college=cand_dict["college"],
                college_tier=cand_dict["college_tier"],
                employment_gap_months=cand_dict["employment_gap_months"],
                zip_code=cand_dict["zip_code"])

            if integrity["status"] == "LOW_CONFIDENCE":
                flagged_count += 1
                flagged_candidates.append({
                    "candidate_id": cid,
                    "filename": filename,
                    "reasons": integrity["reasons"],
                })
                repositories.timeline.log_event(
                    conn, ctx, cid, "Parsing Integrity Warning", "Flagged", " ".join(integrity["reasons"]), actor=actors.SYSTEM)

            added_count += 1
        conn.commit()

    conn.close()
    return {
        "status": "success",
        "added_candidates": added_count,
        "added_count": added_count,
        # Batch-level summary, so a 50-resume upload surfaces one number rather
        # than per-candidate flags the recruiter would have to click through.
        "flagged_count": flagged_count,
        "flagged_candidates": flagged_candidates,
        "total_candidates": len(load_candidates_from_db()),
    }


# ---------------------------------------------------------------------------
# AI FEEDBACK & LEARNING LAYER (FINAL MAJOR FEATURE)
# ---------------------------------------------------------------------------

FORBIDDEN_PROXY_PATTERNS = [
    r"\bgaps?\b", r"\bemployment\s+gaps?\b", r"\bcareer\s+breaks?\b", r"\bunemployed\b", r"\bparental\b", r"\bmaternity\b",
    r"\bcolleges?\b", r"\buniversit(y|ies)\b", r"\btiers?\b", r"\bivy\s+league\b", r"\bprestige\b", r"\balma\s+mater\b",
    r"\bstanford\b", r"\bberkeley\b", r"\bharvard\b", r"\bmit\b", r"\bivy\b",
    r"\bzips?\b", r"\bzip\s*codes?\b", r"\bneighborhoods?\b", r"\blocations?\b", r"\baddress(es)?\b", r"\bcit(y|ies)\b", r"\bcommutes?\b", r"\brelocate\b",
    r"\bgenders?\b", r"\bwom[ae]n\b", r"\bm[ae]n\b", r"\bfemales?\b", r"\bmales?\b", r"\bmothers?\b", r"\bfathers?\b", r"\bpregnant\b",
    r"\bages?\b", r"\byoung(er)?\b", r"\bold(er)?\b", r"\bsenior\s+citizen\b", r"\bgeneration\b",
    r"\braces?\b", r"\bethnicit(y|ies)\b", r"\bblacks?\b", r"\bwhites?\b", r"\basians?\b", r"\bhispanics?\b", r"\bnationalit(y|ies)\b", r"\bvisas?\b", r"\bforeign\b", r"\baccents?\b", r"\bnatives?\b"
]

def check_proxy_bias_in_feedback(comment: str, corrected_value: str):
    """
    Safety Gate: Detects whether recruiter feedback references forbidden demographic or proxy attributes.
    Quarantines flagged feedback from model learning rules.
    """
    text = f"{comment or ''} {corrected_value or ''}".lower()
    for pat in FORBIDDEN_PROXY_PATTERNS:
        match = re.search(pat, text)
        if match:
            matched_word = match.group(0)
            return True, f"Feedback references protected demographic/proxy factor '{matched_word}'. Quarantined from learning."
    return False, ""


@app.post("/ai/feedback")
def submit_ai_feedback(req: FeedbackSubmissionRequest):
    """
    Submits human feedback on AI output quality.
    Runs safety gate to detect and quarantine any protected proxy bias factors.
    """
    is_biased, bias_reason = check_proxy_bias_in_feedback(req.comment, req.corrected_value)
    status = "PROXY_BIAS_RISK" if is_biased else "LOGGED"

    conn = get_conn()
    cursor = conn.cursor()
    repositories.feedback.insert_feedback(
        conn, default_org_context(),
        candidate_id=req.candidate_id,
        job_id=req.job_id or "job_001",
        feedback_type=req.feedback_type,
        ai_feature=req.ai_feature,
        target=req.target,
        rating=req.rating,
        comment=req.comment or "",
        corrected_value=req.corrected_value or "",
        status=status,
        bias_flag_reason=bias_reason,
    )
    feedback_id = cursor.lastrowid
    conn.commit()
    conn.close()

    return {
        "status": "success",
        "feedback_id": feedback_id,
        "feedback_status": status,
        "is_quarantined": is_biased,
        "quarantine_reason": bias_reason if is_biased else None,
        "message": "Feedback safely recorded for quality auditing and pattern learning." if not is_biased else "Feedback recorded and quarantined by Safety Gate (Proxy Bias Risk detected)."
    }


@app.get("/ai/feedback")
def get_ai_feedback_history():
    """Returns all recorded feedback events."""
    conn = get_conn()
    rows = repositories.feedback.list_feedback(conn, default_org_context())
    conn.close()

    results = []
    for r in rows:
        results.append({
            "id": r["id"],
            "candidate_id": r["candidate_id"],
            "job_id": r["job_id"],
            "feedback_type": r["feedback_type"],
            "ai_feature": r["ai_feature"],
            "target": r["target"],
            "rating": r["rating"],
            "comment": r["comment"],
            "corrected_value": r["corrected_value"],
            "created_at": r["created_at"],
            "status": r["status"],
            "bias_flag_reason": r["bias_flag_reason"]
        })
    return {"total": len(results), "feedback": results}


IMPROVEMENT_APPROVED = "IMPROVEMENT_APPROVED"
REPORTS_AN_ERROR = ("INCORRECT", "PARTIALLY_CORRECT", "MISSING")


class ImprovementApprovalIn(BaseModel):
    feature: str = Field(..., max_length=200)
    target: str = Field(..., max_length=500)


def improvement_for(target: str) -> str:
    return f"Require explicit verified project evidence before marking '{target}' as MATCHED."


def improvement_approvals(conn, ctx) -> Dict[Any, Dict[str, str]]:
    """Who approved which suggestion, read back from the audit log."""
    found = {}
    for e in repositories.ledger.list_since_clear(conn, ctx, IMPROVEMENT_APPROVED):
        detail = json.loads(e["detail"])
        found[(detail["feature"], detail["target"])] = {"by": e["actor_label"], "at": e["occurred_at"]}
    return found


@app.post("/ai/improvements/approve")
def approve_improvement(req: ImprovementApprovalIn):
    """Record that a person approved a suggestion. It changes no score, prompt or model."""
    conn = get_conn()
    ctx = default_org_context()
    try:
        conn.execute("BEGIN IMMEDIATE")  # two people approving at once leave one entry
        reports = sum(1 for r in repositories.feedback.list_feedback(conn, ctx)
                      if r["status"] != "PROXY_BIAS_RISK" and r["feedback_type"] in REPORTS_AN_ERROR
                      and (r["ai_feature"] or "SKILL_MATCH", r["target"] or "General") == (req.feature, req.target))
        if reports < 2:
            raise HTTPException(404, "There is no such suggestion.")
        if (req.feature, req.target) in improvement_approvals(conn, ctx):
            raise HTTPException(409, "This suggestion is already approved.")
        repositories.ledger.append(conn, ctx, IMPROVEMENT_APPROVED, req.target, {
            "feature": req.feature, "target": req.target,
            "improvement": improvement_for(req.target), "reports": reports})
        conn.commit()
        return {"status": "approved", "approval": improvement_approvals(conn, ctx)[(req.feature, req.target)]}
    finally:
        conn.close()


@app.post("/ai/learning-analysis")
def get_ai_learning_analysis():
    """
    Analyzes accumulated feedback, detects recurring error patterns,
    invokes Gemini learning synthesis, and surfaces human-approvable recommendations.
    Guarantees that engine.py scoring formula and rankings remain untouched.
    """
    conn = get_conn()
    rows = repositories.feedback.list_feedback(conn, default_org_context(), newest_first=False)
    approvals = improvement_approvals(conn, default_org_context())
    conn.close()

    total_count = len(rows)
    feature_counts = {}
    feature_correct = {}
    recurring_map = {}
    quarantined = []
    valid_feedback_for_llm = []

    for r in rows:
        feat = r["ai_feature"] or "SKILL_MATCH"
        fb_type = r["feedback_type"]
        is_correct = fb_type == "CORRECT"

        if r["status"] == "PROXY_BIAS_RISK":
            quarantined.append({
                "id": r["id"],
                "target": r["target"],
                "comment": r["comment"],
                "reason": r["bias_flag_reason"],
                "status": "PROXY_BIAS_RISK",
                "created_at": r["created_at"]
            })
            continue

        valid_feedback_for_llm.append(dict(r))

        # Only people's ratings count. Quarantined ones were skipped above.
        if fb_type in ("CORRECT", "INCORRECT", "PARTIALLY_CORRECT", "MISSING", "IRRELEVANT"):
            feature_counts[feat] = feature_counts.get(feat, 0) + 1
            if is_correct:
                feature_correct[feat] = feature_correct.get(feat, 0) + 1

        if fb_type in REPORTS_AN_ERROR:
            key = (feat, r["target"] or "General")
            if key not in recurring_map:
                recurring_map[key] = {
                    "feature": feat,
                    "target": r["target"] or "General",
                    "count": 0,
                    "examples": []
                }
            recurring_map[key]["count"] += 1
            if r["comment"]:
                recurring_map[key]["examples"].append(r["comment"])

    accuracy_by_feature = {f: round(feature_correct.get(f, 0) / n, 2) for f, n in feature_counts.items()}
    ratings_by_feature = {f: {"correct": feature_correct.get(f, 0), "total": n} for f, n in feature_counts.items()}

    # Format recurring issues
    recurring_issues = []
    recommended_improvements = []

    for (feat, tgt), data in recurring_map.items():
        if data["count"] >= 2:
            issue_title = f"{feat}: Semantic overreach / mismatch on '{tgt}'"
            recurring_issues.append({
                "feature": feat,
                "target": tgt,
                "issue": issue_title,
                "frequency": data["count"],
                "evidence_examples": data["examples"][:3],
                "improvement": improvement_for(tgt),
                "approval": approvals.get((feat, tgt)),
            })
            recommended_improvements.append(improvement_for(tgt))

    # Invoke Gemini for Learning Summary Synthesis
    gemini_summary = None
    try:
        gemini_summary = ai_llm_summarize_feedback(valid_feedback_for_llm)
    except Exception:
        gemini_summary = None  # unavailable is reported as unavailable

    return {
        "status": "success",
        "total_feedback": total_count,
        "accuracy_by_feature": accuracy_by_feature,
        "ratings_by_feature": ratings_by_feature,
        "recurring_issues": recurring_issues,
        "recommended_improvements": recommended_improvements,
        "quarantined_proxy_biases": quarantined,
        "gemini_summary": gemini_summary,
        "human_approval_required": True,
        "scoring_formula_invariance": "The deterministic scoring formula (0.50 Skill + 0.30 Assessment + 0.20 Exp) remains locked and strictly unchanged."
    }


# =========================================================================
# SYSTEM EVALUATION & ACCURACY BENCHMARK ENDPOINT (STEP 10)
# =========================================================================
from evaluation_benchmark import CANDIDATE_GROUND_TRUTH, evaluate_screening_system, evaluate_ranking_quality

@app.post("/ai/evaluate-system")
def get_system_evaluation():
    """
    Quantitative Evaluation Benchmark for GlassBox:
    Calculates Accuracy, Precision, Recall, F1, FPR, FNR, 3-Class Confusion Matrix,
    Error Categorization, and NDCG Ranking Quality against a fixed set of reference labels.
    Strictly zero candidate PII exposed.
    """
    conn = get_conn()
    c_rows = repositories.candidates.list_merit_rows(conn, default_org_context())
    conn.close()

    # Only people a human has labelled can be scored; applicants to other jobs are not.
    c_rows = [r for r in c_rows if r["id"] in CANDIDATE_GROUND_TRUTH]
    candidates_data = []
    for r in c_rows:
        candidates_data.append({
            "id": r["id"],
            "skills": json.loads(r["skills"]) if r["skills"] else [],
            "years_experience": float(r["years_experience"] or 0.0),
            "evidence_snippets": json.loads(r["evidence_snippets"]) if r["evidence_snippets"] else [],
            "assessment_score": float(r["assessment_score"] or 0.0)
        })

    if not candidates_data:
        sample_path = os.path.join(os.path.dirname(__file__), "sample_data.json")
        if os.path.exists(sample_path):
            with open(sample_path, "r", encoding="utf-8") as sf:
                sdata = json.load(sf)
                candidates_data = sdata.get("candidates", [])

    jd = load_jd_from_db()
    req_skills = jd.required_skills if jd else [
        "Python", "React", "SQL", "FastAPI", 
        "Machine Learning", "System Design", "Cloud/AWS", "Communication"
    ]

    # Evaluate semantic matching accuracy & confusion matrix
    eval_result = evaluate_screening_system(candidates_data, req_skills)

    # Evaluate ranking NDCG & precision@K
    try:
        rank_res = rank()
        ranked_cids = [c["candidate_id"] for c in rank_res.get("results", [])
                       if c["candidate_id"] in CANDIDATE_GROUND_TRUTH]
        ranking_eval = evaluate_ranking_quality(ranked_cids)
    except Exception:
        ranking_eval = None  # unavailable is reported as unavailable

    eval_result["ranking_metrics"] = ranking_eval
    return eval_result


# ---------------------------------------------------------------------------
# CANDIDATE SELECTION & FINAL HUMAN DECISION WORKFLOW
# ---------------------------------------------------------------------------

@app.post("/candidate/selection/toggle")
def toggle_candidate_selection(req: SelectionToggleRequest):
    """Toggles selection of a candidate into the recruiter's final review pool (SQLite persistent)."""
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    
    # Resolve job_id
    j_id = req.job_id or "job_001"
    j_row = find_job_row(conn, j_id)
    if j_row:
        j_id = j_row["id"]
    else:
        j_id = repositories.jobs.first_job_id(conn, ctx)
        
    existing = repositories.selections.find_for_candidate(conn, ctx, req.candidate_id, j_id, req.job_id)

    cid_num = req.candidate_id.replace("C", "")
    blind_label = f"Candidate #{cid_num}"

    # If candidate is already in active selected status, clicking toggle deselects them
    if existing and existing["status"] in ("SELECTED", "FINAL_INTERVIEW", "FINAL_REVIEW"):
        repositories.selections.delete_selection(conn, ctx, existing["id"])
        # Decisions are filed under the job the person applied to.
        repositories.overrides.withdraw_latest(conn, ctx, candidate_job_id(req.candidate_id), req.candidate_id)
        repositories.timeline.log_event(
            conn, ctx, req.candidate_id, "Candidate Deselected", "Audited", f"{blind_label} deselected from final review pool.")
        conn.commit()
        conn.close()
        return {
            "status": "unselected",
            "selected": False,
            "job_id": j_id,
            "candidate_id": req.candidate_id,
            "message": f"{blind_label} removed from Selected Candidates."
        }
    else:
        # If candidate was REJECTED/DECLINED or not selected, selecting marks them as SELECTED
        try:
            ensure_decision(conn, ctx, req.candidate_id, True)
        except HTTPException:
            conn.close()
            raise
        repositories.selections.upsert_decision(
            conn, ctx, j_id, req.candidate_id, "SELECTED", "Selected for Review")

        repositories.timeline.log_event(
            conn, ctx, req.candidate_id, "Candidate Selected", "Complete", f"{blind_label} selected by recruiter for final review pool.")
        conn.commit()
        conn.close()
        return {
            "status": "selected",
            "selected": True,
            "job_id": j_id,
            "candidate_id": req.candidate_id,
            "message": f"{blind_label} added to Selected Candidates."
        }


@app.post("/candidate/selection/update-status")
def update_candidate_selection_status(req: SelectionStatusRequest):
    """Updates candidate decision status: SELECTED, FINAL_INTERVIEW, REJECTED, FINAL_REVIEW."""
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    
    j_id = req.job_id or "job_001"
    j_row = find_job_row(conn, j_id)
    if j_row:
        j_id = j_row["id"]
    else:
        j_id = repositories.jobs.first_job_id(conn, ctx)

    try:
        if req.status != "REJECTED" and req.status not in ADVANCED_STATUSES:
            raise HTTPException(422, "Status must be REJECTED or one of " + ", ".join(ADVANCED_STATUSES))
        ensure_decision(conn, ctx, req.candidate_id, req.status != "REJECTED")
    except HTTPException:
        conn.close()
        raise
    repositories.selections.upsert_decision(
        conn, ctx, j_id, req.candidate_id, req.status, req.final_decision or req.status)

    cid_num = req.candidate_id.replace("C", "")
    blind_label = f"Candidate #{cid_num}"

    # Log timeline event
    if req.status == "FINAL_INTERVIEW":
        step = "Final Decision: Advanced"
        desc = f"{blind_label} advanced to Final Interview stage by recruiter."
    elif req.status == "REJECTED":
        step = "Final Decision: Rejected"
        desc = f"{blind_label} rejected in final human review."
    else:
        step = f"Review Status: {req.status}"
        desc = f"{blind_label} review status updated to {req.status}."

    repositories.timeline.log_event(conn, ctx, req.candidate_id, step, "Audited", desc)

    conn.commit()
    conn.close()

    return {
        "status": "success",
        "job_id": j_id,
        "candidate_id": req.candidate_id,
        "new_status": req.status,
        "final_decision": req.final_decision or req.status,
        "message": f"{blind_label} status updated to {req.status}."
    }


@app.get("/job/{job_id}/selections")
def get_job_selections(job_id: str):
    """Returns all candidates selected by recruiter for the specified job opening."""
    conn = get_conn()
    ctx = default_org_context()
    
    j_id = job_id
    j_row = find_job_row(conn, j_id)
    if j_row:
        j_id = j_row["id"]
        job_title = j_row["title"]
        job_code = j_row["job_code"]
    else:
        job_title = "Senior Software Engineer"
        job_code = "GH-2026-001"

    sel_rows = repositories.selections.list_selections(conn, ctx, j_id, order="oldest")

    if not sel_rows:
        conn.close()
        return {
            "job_id": j_id,
            "job_code": job_code,
            "job_title": job_title,
            "total_selected": 0,
            "selections": []
        }

    # Fetch candidate scoring & audit records for this role only
    candidates = load_candidates_from_db(j_id)
    jd = load_jd_for_job(j_id)
    criteria = load_evaluation_criteria()
    ranked_list = rank_candidates(candidates, jd, criteria) if candidates and jd else []
    rank_map = {r["candidate_id"]: r for r in ranked_list}
    cand_records = load_candidate_records_dict()

    selections = []
    for s in sel_rows:
        cid = s["candidate_id"]
        r = rank_map.get(cid, {})
        rec = cand_records.get(cid, {})
        audit_row = repositories.candidates.get_candidate_identity(conn, default_org_context(), cid)
        
        is_revealed = bool(audit_row["identity_revealed"]) if audit_row else False
        cid_num = cid.replace("C", "")
        blind_label = f"Candidate #{cid_num}"

        cand_data = {
            "selection_id": s["id"],
            "candidate_id": cid,
            "blind_label": blind_label,
            "status": s["status"] or "SELECTED",
            "selected_at": s["selected_at"],
            "selected_by": s["selected_by"],
            "final_decision": s["final_decision"],
            "final_decision_at": s["final_decision_at"],
            # None when this person was not ranked: a missing score is never filled in.
            "rank": r.get("rank"),
            "final_score": r.get("final_score"),
            "skill_score": r.get("skill_score"),
            "assessment_score": r.get("assessment_score"),
            "exp_score": r.get("exp_score"),
            "years_experience": rec.get("years_experience"),
            "skills": rec.get("skills", []),
            "match_tier": match_tier(r["final_score"]) if r else None,
            "consistency": r.get("consistency"),
            "identity_revealed": is_revealed
        }

        if is_revealed and audit_row and access.allowed(access.IDENTITY):
            cand_data["name"] = audit_row["name"]
            cand_data["email"] = audit_row["email"]
            cand_data["phone"] = audit_row["phone"]
            cand_data["location"] = audit_row["location"]
            cand_data["college"] = audit_row["college"]

        selections.append(cand_data)

    conn.close()
    return {
        "job_id": j_id,
        "job_code": job_code,
        "job_title": job_title,
        "total_selected": len(selections),
        "selections": selections
    }


# ---------------------------------------------------------------------------
# EVIDENCE CONFLICT DETECTOR ENDPOINTS
# ---------------------------------------------------------------------------

class ConflictReviewRequest(BaseModel):
    status: str = Field(..., description="'CONFIRMED' or 'DISMISSED'")
    reviewer_notes: Optional[str] = None
    create_feedback: Optional[bool] = False


@app.get("/candidate/{candidate_id}/conflicts")
def get_candidate_conflicts_endpoint(candidate_id: str, job_id: Optional[str] = "job_001"):
    """
    Returns detected cross-source evidence conflicts for a candidate.
    Checks Resume Claims vs Technical Assessment vs Experience Chronology vs Role Requirements.
    """
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()

    # Resolve job_id
    j_id = job_id or "job_001"
    j_row = find_job_row(conn, j_id)
    if j_row:
        j_id = j_row["id"]

    # Fetch candidate details
    cand_row = repositories.candidates.get_candidate(conn, default_org_context(), candidate_id)
    if not cand_row:
        conn.close()
        return {"candidate_id": candidate_id, "conflicts": [], "has_conflict": False, "count": 0}

    skills = json.loads(cand_row["skills"]) if cand_row["skills"] else []
    evidence_snips = json.loads(cand_row["evidence_snippets"]) if cand_row["evidence_snippets"] else []
    raw_text = cand_row["raw_resume_text"] if "raw_resume_text" in cand_row.keys() else ""
    years_exp = float(cand_row["years_experience"]) if cand_row["years_experience"] else 0.0

    # Fetch assessment scores
    skill_evidence = {}
    ass_row = repositories.candidates.get_assessment_submission(conn, ctx, candidate_id, "skill_scores")
    if ass_row and ass_row["skill_scores"]:
        try:
            skill_evidence = json.loads(ass_row["skill_scores"])
        except Exception:
            pass

    # Imported candidates carry their assessment evidence on the candidate row.
    # With no evidence there is nothing to conflict with, so none is made up.
    if not skill_evidence and cand_row["assessment_skill_evidence"]:
        skill_evidence = json.loads(cand_row["assessment_skill_evidence"])

    # Fetch job requirements
    job_reqs = []
    job_desc_row = repositories.jobs.get_active_job_description(conn, ctx)
    if job_desc_row and job_desc_row["required_skills"]:
        try:
            job_reqs = json.loads(job_desc_row["required_skills"])
        except Exception:
            pass

    # Detect conflicts deterministically
    detected = detect_evidence_conflicts_for_candidate(
        candidate_id=candidate_id,
        job_id=j_id,
        candidate_skills=skills,
        evidence_snippets=evidence_snips,
        assessment_skill_evidence=skill_evidence,
        years_experience=years_exp,
        raw_resume_text=raw_text,
        job_required_skills=job_reqs
    )

    # Sync to DB
    sync_conflicts_to_db(conn, detected)

    # Fetch all records with current human review status
    db_conflicts = get_candidate_conflicts_from_db(conn, candidate_id, j_id)
    conn.close()

    open_conflicts = [c for c in db_conflicts if c["status"] in ("OPEN", "CONFIRMED")]
    has_conflict = len(open_conflicts) > 0
    highest_severity = None
    if has_conflict:
        severities = [c["severity"] for c in open_conflicts]
        if "HIGH" in severities:
            highest_severity = "HIGH"
        elif "MEDIUM" in severities:
            highest_severity = "MEDIUM"
        else:
            highest_severity = "LOW"

    return {
        "candidate_id": candidate_id,
        "conflicts": db_conflicts,
        "has_conflict": has_conflict,
        "count": len(open_conflicts),
        "highest_severity": highest_severity,
        "badge_label": f"Evidence Conflict ({highest_severity})" if has_conflict else "Consistent Evidence",
        "is_consistent": not has_conflict
    }


@app.post("/conflict/{conflict_id}/review")
def review_conflict_endpoint(conflict_id: int, req: ConflictReviewRequest):
    """
    Records a human review decision on an evidence conflict:
    - CONFIRMED: Human recruiter verified the evidence sources disagree.
    - DISMISSED: Human recruiter determined the disagreement is not material.
    Optionally logs into ai_feedback for recurring pattern detection & learning.
    """
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()

    row = repositories.conflicts.get_conflict(conn, ctx, conflict_id)
    if not row:
        conn.close()
        raise HTTPException(404, "Evidence conflict record not found.")

    status = req.status.upper()
    if status not in ("CONFIRMED", "DISMISSED", "REVIEWED"):
        status = "REVIEWED"

    repositories.conflicts.record_review(
        conn, ctx, conflict_id, status,
        req.reviewer_notes or "", actors.current().label)

    # Log to candidate timeline
    cid = row["candidate_id"]
    skill = row["skill"]
    repositories.timeline.log_event(
        conn, ctx, cid, "Evidence Conflict Reviewed", "Audited",
        f"Recruiter {status.lower()} evidence conflict on {skill}: {req.reviewer_notes or 'Human review completed.'}")

    # If confirmed and feedback requested, log to ai_feedback table
    if status == "CONFIRMED" or req.create_feedback:
        repositories.feedback.insert_feedback(
            conn, ctx,
            candidate_id=cid, job_id=row["job_id"],
            feedback_type="evidence_conflict", ai_feature="Cross-Source Corroboration",
            target=skill, rating=None,
            comment=f"Confirmed evidence conflict on {skill}: {row['explanation']}",
            corrected_value=f"Require explicit corroborating assessment evidence before crediting {skill}.",
            status="APPROVED", bias_flag_reason=None)

    conn.commit()
    conn.close()

    return {
        "status": "success",
        "conflict_id": conflict_id,
        "review_status": status,
        "message": f"Conflict review recorded as {status}."
    }


# ---------------------------------------------------------------------------
# POST-SHORTLIST CONSENT-BASED LINKEDIN VERIFICATION ENDPOINTS
# ---------------------------------------------------------------------------

class VerificationRequestPayload(BaseModel):
    candidate_id: str
    job_id: str

class ConsentPayload(BaseModel):
    consent: bool

class ReviewPayload(BaseModel):
    action: str  # 'Accept Clarification', 'Request Another Document', 'Mark Verified', 'Mark Unresolved', 'Take No Action'
    notes: Optional[str] = None

@app.post("/verification/request")
def request_verification(payload: VerificationRequestPayload):
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    
    # Verify candidate is in candidate_selection table (shortlisted)
    # The payload.job_id might be job_code or id, let's resolve it.
    j_id = payload.job_id
    j_row = find_job_row(conn, j_id)
    if j_row:
        j_id = j_row["id"]

    sel = repositories.selections.get_selection(conn, ctx, j_id, payload.candidate_id)
    if not sel:
        conn.close()
        raise HTTPException(status_code=400, detail="Verification can only be requested for shortlisted candidates.")

    # Check if request already exists
    req = repositories.verification.get_request_for_candidate(conn, ctx, payload.candidate_id, j_id)

    if req:
        repositories.verification.reopen_request(conn, ctx, req["id"])
        req_id = req["id"]
    else:
        req_id = repositories.verification.create_request(conn, ctx, payload.candidate_id, j_id)

    # Add audit event
    repositories.verification.add_audit_event(
        conn, ctx, req_id, "Verification Requested", actors.current().label,
        json.dumps({"candidate_id": payload.candidate_id, "job_id": j_id}))

    # Log to timeline
    repositories.timeline.log_event(
        conn, ctx, payload.candidate_id, "Verification Requested", "Pending",
        "Professional verification requested.", job_id=j_id)

    conn.commit()
    conn.close()
    return {"status": "success", "verification_id": req_id, "message": "Verification requested successfully."}


@app.post("/verification/{req_id}/consent")
def submit_consent(req_id: int, payload: ConsentPayload):
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    
    req = repositories.verification.get_request(conn, ctx, req_id)
    if not req:
        conn.close()
        raise HTTPException(status_code=404, detail="Verification request not found.")
        
    consent_str = "Granted" if payload.consent else "Declined"
    status = "Consent Received" if payload.consent else "Unresolved"
    
    repositories.verification.set_consent(conn, ctx, req_id, consent_str, status)
    
    cursor.execute(
        "INSERT INTO verification_audit_events (verification_request_id, event_type, actor, metadata) VALUES (?, ?, ?, ?)",
        (req_id, f"Consent {consent_str}", actors.candidate().label, json.dumps({"consent": payload.consent}))
    )

    repositories.timeline.log_event(
        conn, ctx, req["candidate_id"], f"Consent {consent_str}", "Completed",
        f"Candidate {consent_str.lower()} consent for verification.", job_id=req["job_id"], actor=actors.candidate())
    
    conn.commit()
    conn.close()
    return {"status": "success", "message": f"Consent recorded as {consent_str}."}


def _record_linkedin_confirmation(
    conn,
    ctx,
    cursor,
    req,
    name: str,
    email: str,
    picture_url: str = "",
    linkedin_sub: str = "",
    auth_method: str = "mock",
    description: str = "LinkedIn Sign-In Confirmed via OpenID Connect.",
):
    """
    Shared write path for a completed LinkedIn sign-in.

    Writes the linkedin_verifications row plus the verification_requests status,
    verification_audit_events and candidate_timeline entries. Both the legacy
    manual endpoint and the real OpenID Connect callback funnel through here so
    the audit trail is identical regardless of how the step was completed.

    DB values (identity_status = 'Verified', event_type = 'LinkedIn Connected')
    are intentionally left unchanged. Only the human-readable description uses
    the "Sign-In Confirmed" wording required by LinkedIn's marketing terms.
    """
    req_id = req["id"]

    existing = cursor.execute(
        "SELECT * FROM linkedin_verifications WHERE verification_request_id = ?", (req_id,)
    ).fetchone()
    if existing:
        cursor.execute(
            "UPDATE linkedin_verifications SET identity_status = 'Verified', name = ?, email = ?, "
            "picture_url = ?, linkedin_sub = ?, auth_method = ?, verified_at = CURRENT_TIMESTAMP WHERE id = ?",
            (name, email, picture_url, linkedin_sub, auth_method, existing["id"])
        )
    else:
        cursor.execute(
            "INSERT INTO linkedin_verifications "
            "(verification_request_id, candidate_id, provider, identity_status, name, email, "
            "picture_url, linkedin_sub, auth_method, verified_at) "
            "VALUES (?, ?, 'LinkedIn', 'Verified', ?, ?, ?, ?, ?, CURRENT_TIMESTAMP)",
            (req_id, req["candidate_id"], name, email, picture_url, linkedin_sub, auth_method)
        )

    repositories.verification.set_status(conn, ctx, req_id, "LinkedIn Connected")

    # Audit metadata deliberately records only non-sensitive identity claims.
    # Access tokens and the client secret are never persisted or logged.
    cursor.execute(
        "INSERT INTO verification_audit_events (verification_request_id, event_type, actor, metadata) "
        "VALUES (?, 'LinkedIn Connected', ?, ?)",
        (req_id, actors.candidate().label, json.dumps({
            "event": "LinkedIn Sign-In Confirmed",
            "name": name,
            "email": email,
            "linkedin_sub": linkedin_sub,
            "auth_method": auth_method,
        }))
    )

    repositories.timeline.log_event(
        conn, ctx, req["candidate_id"], "LinkedIn Sign-In Confirmed", "Completed",
        description, job_id=req["job_id"])


def _load_consented_request(conn, ctx, req_id: int):
    """Fetch this organization's verification request and enforce the consent gate."""
    req = repositories.verification.get_request(conn, ctx, req_id)
    if not req:
        raise HTTPException(status_code=404, detail="Verification request not found.")
    if req["consent_status"] != "Granted":
        raise HTTPException(status_code=400, detail="Candidate consent is required before connecting LinkedIn.")
    return req


@app.post("/verification/{req_id}/linkedin/connect")
def connect_linkedin(req_id: int, name: str, email: str):
    """Legacy/manual path: records a LinkedIn sign-in from supplied values."""
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()

    try:
        req = _load_consented_request(conn, ctx, req_id)
    except HTTPException:
        conn.close()
        raise

    _record_linkedin_confirmation(
        conn, ctx,
        cursor, req, name, email,
        auth_method="manual",
        description="LinkedIn Sign-In Confirmed (manually recorded).",
    )

    conn.commit()
    conn.close()
    return {"status": "success", "name": name, "email": email}


# ---------------------------------------------------------------------------
# SIGN IN WITH LINKEDIN USING OPENID CONNECT
#
# LinkedIn's docs state this flow "does not verify user identities and should
# not be marketed as such." It confirms control of a LinkedIn account only.
# All user-facing copy says "LinkedIn Sign-In Confirmed" / "Account Confirmed".
# This signal is recorded for audit purposes and is never fed into scoring.
# ---------------------------------------------------------------------------

def _purge_expired_states(conn, ctx):
    repositories.verification.purge_expired_states(conn, ctx, time.time())


def _frontend_redirect(req_id, outcome: str, reason: str = "") -> RedirectResponse:
    """Build the SPA redirect target for a finished (or failed) sign-in attempt."""
    params = {"linkedin": outcome}
    if reason:
        params["reason"] = reason
    return RedirectResponse(
        url=f"{FRONTEND_URL}/hr/verification/{req_id}?{urlencode(params)}",
        status_code=302,
    )


@app.get("/auth/linkedin/login")
def linkedin_login(req_id: int):
    """
    Begin the OpenID Connect authorization flow for a consented verification request.

    Returns 200 JSON with configured=false when no client credentials are present,
    so the demo degrades to manual document verification instead of crashing.
    """
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()

    try:
        _load_consented_request(conn, ctx, req_id)
    except HTTPException:
        conn.close()
        raise

    if not linkedin_is_configured():
        conn.close()
        return {
            "configured": False,
            "message": "LinkedIn sign-in is not configured for this environment. "
                       "Falling back to manual document verification."
        }

    state = secrets.token_urlsafe(32)
    now = time.time()

    _purge_expired_states(conn, ctx)
    cursor.execute(
        "INSERT INTO linkedin_oauth_states (state, verification_request_id, created_at, expires_at, used) "
        "VALUES (?, ?, ?, ?, 0)",
        (state, req_id, now, now + LINKEDIN_STATE_TTL_SECONDS)
    )
    conn.commit()
    conn.close()

    query = urlencode({
        "response_type": "code",
        "client_id": LINKEDIN_CLIENT_ID,
        "redirect_uri": LINKEDIN_REDIRECT_URI,
        "scope": LINKEDIN_SCOPE,
        "state": state,
    })
    return RedirectResponse(url=f"{LINKEDIN_AUTH_URL}?{query}", status_code=302)


@app.get("/auth/linkedin/callback")
def linkedin_callback(
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    error_description: Optional[str] = None,
):
    """
    OpenID Connect redirect target. Always redirects back to the SPA - never
    returns raw JSON and never raises an unhandled 500, since a browser lands here.
    """
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()

    # --- Validate state first (CSRF protection). Unknown/expired/reused => reject. ---
    if not state:
        conn.close()
        return _frontend_redirect("unknown", "error", "missing_state")

    _purge_expired_states(conn, ctx)
    # Scoped: a state whose verification request belongs to another organization
    # is treated as unknown, and is NOT burned -- burning it would let one
    # organization invalidate another organization's pending sign-in.
    row = repositories.verification.get_oauth_state(conn, ctx, state)

    if not row or row["used"] or row["expires_at"] < time.time():
        # Burn the token on any suspicious hit so it cannot be retried.
        repositories.verification.consume_oauth_state(conn, ctx, state)
        conn.commit()
        conn.close()
        return _frontend_redirect("unknown", "error", "invalid_state")

    req_id = row["verification_request_id"]
    # Single-use: consume the state immediately, before any network call.
    repositories.verification.consume_oauth_state(conn, ctx, state)
    conn.commit()

    # --- Candidate declined on LinkedIn's consent screen, or LinkedIn errored. ---
    if error or not code:
        conn.close()
        return _frontend_redirect(req_id, "error", error or "missing_code")

    req = repositories.verification.get_request(conn, ctx, req_id)
    if not req:
        conn.close()
        return _frontend_redirect(req_id, "error", "request_not_found")
    if req["consent_status"] != "Granted":
        conn.close()
        return _frontend_redirect(req_id, "error", "consent_not_granted")

    # --- Exchange the authorization code for an access token. ---
    try:
        token_res = requests.post(
            LINKEDIN_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "client_id": LINKEDIN_CLIENT_ID,
                "client_secret": LINKEDIN_CLIENT_SECRET,
                "redirect_uri": LINKEDIN_REDIRECT_URI,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=15,
        )
    except requests.RequestException:
        conn.close()
        return _frontend_redirect(req_id, "error", "token_request_failed")

    if token_res.status_code != 200:
        # Surface only LinkedIn's error code (e.g. invalid_grant), never the body,
        # which can echo back request parameters.
        try:
            reason = (token_res.json() or {}).get("error") or "token_exchange_failed"
        except ValueError:
            reason = "token_exchange_failed"
        conn.close()
        return _frontend_redirect(req_id, "error", str(reason)[:64])

    try:
        access_token = (token_res.json() or {}).get("access_token")
    except ValueError:
        access_token = None
    if not access_token:
        conn.close()
        return _frontend_redirect(req_id, "error", "no_access_token")

    # --- Fetch the OIDC userinfo claims. The token is used, never stored or logged. ---
    try:
        info_res = requests.get(
            LINKEDIN_USERINFO_URL,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=15,
        )
    except requests.RequestException:
        conn.close()
        return _frontend_redirect(req_id, "error", "userinfo_request_failed")

    if info_res.status_code != 200:
        conn.close()
        return _frontend_redirect(req_id, "error", "userinfo_failed")

    try:
        claims = info_res.json() or {}
    except ValueError:
        conn.close()
        return _frontend_redirect(req_id, "error", "userinfo_malformed")

    name = (claims.get("name") or " ".join(
        x for x in [claims.get("given_name"), claims.get("family_name")] if x
    ) or "").strip()
    email = (claims.get("email") or "").strip()
    picture_url = (claims.get("picture") or "").strip()
    linkedin_sub = (claims.get("sub") or "").strip()

    if not linkedin_sub:
        conn.close()
        return _frontend_redirect(req_id, "error", "missing_subject")

    try:
        _record_linkedin_confirmation(
            conn, ctx,
            cursor, req, name, email,
            picture_url=picture_url,
            linkedin_sub=linkedin_sub,
            auth_method="oidc",
            description="LinkedIn Sign-In Confirmed via OpenID Connect. "
                        "Confirms control of a LinkedIn account; not an identity verification.",
        )
        conn.commit()
    except Exception:
        conn.rollback()
        conn.close()
        return _frontend_redirect(req_id, "error", "persist_failed")

    conn.close()
    return _frontend_redirect(req_id, "success")


@app.post("/verification/{req_id}/document")
def upload_supporting_document(req_id: int, filename: str, document_type: str = "Experience Letter"):
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    
    req = repositories.verification.get_request(conn, ctx, req_id)
    if not req:
        conn.close()
        raise HTTPException(status_code=404, detail="Verification request not found.")
        
    cursor.execute(
        "INSERT INTO supporting_documents (verification_request_id, candidate_id, document_type, filename, status) VALUES (?, ?, ?, ?, 'Uploaded')",
        (req_id, req["candidate_id"], document_type, filename)
    )
    
    repositories.verification.set_status(conn, ctx, req_id, "Evidence Review")
    
    cursor.execute(
        "INSERT INTO verification_audit_events (verification_request_id, event_type, actor, metadata) VALUES (?, 'Document Uploaded', ?, ?)",
        (req_id, actors.candidate().label, json.dumps({"filename": filename, "document_type": document_type}))
    )

    repositories.timeline.log_event(
        conn, ctx, req["candidate_id"], "Document Uploaded", "Completed",
        f"Uploaded supporting document: {filename}", job_id=req["job_id"], actor=actors.candidate())
    
    conn.commit()
    conn.close()
    return {"status": "success", "filename": filename}


# The one scripted document in the demo dataset, used to show what a discrepancy
# looks like. Matched on workspace, candidate and filename, and labelled wherever
# it appears, so it can never be mistaken for a real reading.
DEMO_DOCUMENT = ("C02", "marcus_vance_experience_letter.pdf")
DEMO_CLAIMS = [
    {"claim": "Experience", "resume": "5 years", "document": "3 years", "status": "DIFFERENCE DETECTED", "details": "2 years difference"},
    {"claim": "Role", "resume": "Senior Backend Engineer", "document": "Backend Engineer", "status": "CONSISTENT", "details": ""},
    {"claim": "Company", "resume": "CloudScale AI", "document": "CloudScale AI", "status": "CONSISTENT", "details": ""},
    {"claim": "Dates", "resume": "2021\u20132026", "document": "2023\u20132026", "status": "DIFFERENCE DETECTED", "details": "Dates mismatch"},
]


def verification_claims(conn, ctx, req) -> List[Dict[str, Any]]:
    """What the resume states beside what a person still has to check."""
    docs = [d["filename"] for d in conn.execute(
        "SELECT filename FROM supporting_documents WHERE verification_request_id = ?", (req["id"],))]
    if (repositories.organizations.is_demo_organization(conn, ctx.organization_id)
            and req["candidate_id"] == DEMO_DOCUMENT[0] and DEMO_DOCUMENT[1] in docs):
        return [dict(c, simulated=True) for c in DEMO_CLAIMS]
    cand = repositories.candidates.get_candidate(conn, ctx, req["candidate_id"])
    if not cand or not docs:
        return []
    return [{
        "claim": "Experience", "resume": "%g years" % float(cand["years_experience"] or 0),
        "document": ", ".join(docs), "status": "NEEDS HUMAN CHECK",
        "details": "GlassBox has not read this document.", "simulated": False,
    }]


@app.post("/verification/{req_id}/analyze")
def analyze_verification_evidence(req_id: int):
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    
    req = repositories.verification.get_request(conn, ctx, req_id)
    if not req:
        conn.close()
        raise HTTPException(status_code=404, detail="Verification request not found.")
        
    cand_id = req["candidate_id"]
    claims = verification_claims(conn, ctx, req)
    has_conflict = any(c["status"] == "DIFFERENCE DETECTED" for c in claims)

    # GlassBox receives only a document's filename, so it cannot confirm anything
    # by itself. Every result goes to a person; only they can mark it Verified.
    status = "Human Review Required"
    repositories.verification.set_status(conn, ctx, req_id, status, completed=False)

    if has_conflict:
        repositories.timeline.log_event(
            conn, ctx, cand_id, "Experience discrepancy detected", "Warning",
            "Simulated demo document: resume (5 years) differs from document (3 years).",
            job_id=req["job_id"], actor=actors.SYSTEM)
    repositories.timeline.log_event(
        conn, ctx, cand_id, "Human review pending", "Pending",
        "Documents received. A person must read them before anything is marked verified.",
        job_id=req["job_id"], actor=actors.SYSTEM)

    cursor.execute(
        "INSERT INTO verification_audit_events (verification_request_id, event_type, actor, metadata) VALUES (?, 'Evidence Analyzed', ?, ?)",
        (req_id, actors.SYSTEM.label, json.dumps({"has_conflict": has_conflict, "claims": claims}))
    )
    
    conn.commit()
    conn.close()
    return {"status": "success", "verification_status": status, "claims": claims}


@app.post("/verification/{req_id}/review")
def review_verification(req_id: int, payload: ReviewPayload):
    conn = get_conn()
    ctx = default_org_context()
    cursor = conn.cursor()
    
    req = repositories.verification.get_request(conn, ctx, req_id)
    if not req:
        conn.close()
        raise HTTPException(status_code=404, detail="Verification request not found.")
        
    final_status = "Human Review Required"
    if payload.action in ("Accept Clarification", "Mark Verified"):
        final_status = "Verified"
    elif payload.action == "Mark Unresolved":
        final_status = "Unresolved"
    elif payload.action == "Request Another Document":
        final_status = "Awaiting Consent"
        
    repositories.verification.set_status(conn, ctx, req_id, final_status)
    
    cursor.execute(
        "INSERT INTO verification_audit_events (verification_request_id, event_type, actor, metadata) VALUES (?, ?, ?, ?)",
        (req_id, f"HR Action: {payload.action}", actors.current().label, json.dumps({"notes": payload.notes}))
    )

    repositories.timeline.log_event(
        conn, ctx, req["candidate_id"], f"Verification Action: {payload.action}", "Completed",
        f"Recruiter action: {payload.action}. Notes: {payload.notes or 'No notes.'}", job_id=req["job_id"])
    
    conn.commit()
    conn.close()
    return {"status": "success", "verification_status": final_status}


@app.get("/verification/{candidate_id}")
def get_verification_status(candidate_id: str, job_id: Optional[str] = "job_001"):
    conn = get_conn()
    ctx = default_org_context()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    
    j_id = job_id or "job_001"
    j_row = find_job_row(conn, j_id)
    if j_row:
        j_id = j_row["id"]
        
    req = repositories.verification.get_request_for_candidate(conn, ctx, candidate_id, j_id)
    
    if not req:
        conn.close()
        return {"status": "Not Requested", "message": "No verification request has been initiated."}
        
    req_id = req["id"]
    linkedin = cursor.execute("SELECT * FROM linkedin_verifications WHERE verification_request_id = ?", (req_id,)).fetchone()
    docs = cursor.execute("SELECT * FROM supporting_documents WHERE verification_request_id = ? ORDER BY id", (req_id,)).fetchall()
    events = cursor.execute("SELECT * FROM verification_audit_events WHERE verification_request_id = ? ORDER BY timestamp DESC, id", (req_id,)).fetchall()
    
    claims = []
    if req["status"] in ("Verified", "Human Review Required", "Unresolved"):
        claims = verification_claims(conn, ctx, req)

    res = {
        "id": req["id"],
        "candidate_id": req["candidate_id"],
        "job_id": req["job_id"],
        "status": req["status"],
        "requested_at": req["requested_at"],
        "consent_status": req["consent_status"],
        "consent_timestamp": req["consent_timestamp"],
        "completed_at": req["completed_at"],
        "linkedin": dict(linkedin) if linkedin else None,
        "documents": [dict(d) for d in docs],
        "events": [dict(e) for e in events],
        "claims": claims
    }
    conn.close()
    return res


@app.get("/verification/by-request/{req_id}")
def get_verification_status_by_request(req_id: int):
    """
    Same payload as GET /verification/{candidate_id}, addressed by verification
    request id instead. The SPA's /verification/:id route needs this so a page
    refresh (or the LinkedIn OAuth redirect landing cold) can rehydrate the
    candidate verification screen without already knowing the candidate_id.
    """
    conn = get_conn()
    req = repositories.verification.get_request(conn, default_org_context(), req_id)
    conn.close()

    if not req:
        raise HTTPException(status_code=404, detail="Verification request not found.")

    return get_verification_status(req["candidate_id"], req["job_id"])


@app.get("/verification/{req_id}/timeline")
def get_verification_timeline_endpoint(req_id: int):
    """Audit trail for a verification request this organization owns.

    A request id from another organization yields an empty timeline rather than
    that organization's audit history.
    """
    conn = get_conn()
    ctx = default_org_context()
    events = repositories.verification.list_audit_events(conn, ctx, req_id)
    conn.close()
    return [dict(e) for e in events]


# ---------------------------------------------------------------------------
# ACCOUNTABILITY: audit ledger, impact ratios, candidate explanations
# ---------------------------------------------------------------------------

REVIEW_REQUESTED = "Human Review Requested"
OUTCOME_SHARED = "Outcome Shared"
REVIEW_COMPLETED = "Human Review Completed"
ADVANCED_STATUSES = ("SELECTED", "FINAL_INTERVIEW", "FINAL_REVIEW")


@app.get("/audit-ledger")
def get_audit_ledger(limit: int = Query(50, ge=1, le=500)):
    """The most recent ledger entries, newest first."""
    conn = get_conn()
    rows = repositories.ledger.list_entries(conn, default_org_context(), limit)
    conn.close()
    return {"entries": [{
        "seq": r["seq"], "occurred_at": r["occurred_at"], "event_type": r["event_type"],
        "subject": r["subject"], "actor": r["actor_label"], "actor_kind": r["actor_kind"],
        "detail": json.loads(r["detail"]), "entry_hash": r["entry_hash"],
    } for r in rows]}


@app.get("/audit-ledger/export")
def export_audit_ledger():
    """The whole ledger, to keep outside GlassBox. The /check-log page rechecks it offline."""
    conn = get_conn()
    entries = repositories.ledger.export_entries(conn, default_org_context())
    conn.close()
    return JSONResponse({"format": "glassbox-audit-log", "version": 1, "entries": entries},
                        headers={"Content-Disposition": 'attachment; filename="glassbox-audit-log.json"'})


@app.get("/audit-ledger/verify")
def verify_audit_ledger(anchor_seq: Optional[int] = None, anchor_hash: Optional[str] = None):
    """Recompute the hash chain, optionally against an anchor from an older report."""
    conn = get_conn()
    result = repositories.ledger.verify(conn, default_org_context(), anchor_seq, anchor_hash)
    conn.close()
    if not result["intact"]:
        result["note"] = "The record was changed outside GlassBox. See the listed problems."
    elif result["anchor"] == "MATCHED":
        result["note"] = "The record is intact and still contains the saved anchor."
    else:
        result["note"] = ("The record is internally consistent. To rule out a full rebuild, "
                          "check it against a hash saved from an earlier audit report.")
    return result


@app.get("/job/{job_id}/impact-ratios")
def get_impact_ratios(job_id: str, request: Request):
    """Selection and scoring rates by group, for people responsible for compliance.

    Guarded like the declarations it summarises. Reads results only; nothing here
    reaches scoring, ranking or any AI payload.
    """
    security.require_preauth_privilege(request, security.OP_READ_IMPACT)
    conn = get_conn()
    ctx = default_org_context()
    job = find_job_row(conn, job_id)
    if not job:
        conn.close()
        raise HTTPException(404, "Job opening not found.")
    advanced = {r["candidate_id"] for r in repositories.selections.list_selections(conn, ctx, job["id"])
                if r["status"] in ADVANCED_STATUSES}
    declared = {r["candidate_id"]: r for r in repositories.protected_attributes.list_consented(conn, ctx)}
    repositories.ledger.append(conn, ctx, "IMPACT_RATIOS_READ", job["id"])
    conn.commit()
    conn.close()

    candidates = load_candidates_from_db(job["id"])
    jd = load_jd_for_job(job["id"])
    scores = {r["candidate_id"]: r["final_score"]
              for r in rank_candidates(candidates, jd, load_evaluation_criteria())} if candidates else {}

    def stated(value):
        return value if value and value != "Prefer not to disclose" else None

    tiers = {"tier1": "Tier 1", "tier2": "Tier 2", "tier3": "Tier 3"}
    records = [{
        "score": scores[c.id], "selected": c.id in advanced,
        "college_tier": tiers.get(c.college_tier),
        "employment_gap": "Gap on resume" if c.employment_gap_months else "No gap",
        "community": stated(declared[c.id]["community_category"]) if c.id in declared else None,
        "disability": stated(declared[c.id]["disability_status"]) if c.id in declared else None,
    } for c in candidates]
    return {
        "job_id": job["id"], "job_title": job["title"],
        "applicants": len(records), "advanced": sum(r["selected"] for r in records),
        "tied_at_median": fairness.tied_at_median(records),
        "threshold": fairness.FOUR_FIFTHS, "min_group_size": fairness.MIN_GROUP_SIZE,
        "attributes": fairness.analyse(records, {
            "college_tier": "College tier", "employment_gap": "Employment gap",
            "community": "Community (declared)", "disability": "Disability (declared)"}),
        "disclaimer": ("A ratio below 0.80 is a prompt for human review, not proof of discrimination, "
                       "and a ratio above it is not proof of fairness. This is an internal check, "
                       "not an independent bias audit."),
    }


def shared_outcome(conn, ctx, candidate_id, selection) -> Optional[Dict[str, Any]]:
    """What a recruiter told this applicant, unless the decision has changed since."""
    outcome = None
    for e in repositories.timeline.list_for_candidate(conn, ctx, candidate_id):
        if e["step_name"] in ("Recruiter Decision", "Candidate Deselected"):
            outcome = None
        elif e["step_name"] == OUTCOME_SHARED:
            outcome = {"advanced": e["status"] == "Advanced", "message": e["description"], "at": e["created_at"]}
    now = selection["status"] if selection else None
    if outcome and now and (now == "REJECTED" and outcome["advanced"]
                            or now in ("SELECTED", "FINAL_INTERVIEW", "FINAL_REVIEW") and not outcome["advanced"]):
        return None
    return outcome


@app.get("/candidate/{candidate_id}/explanation")
def get_candidate_explanation(candidate_id: str):
    """How this candidate's result was reached, in plain language. Contains no PII."""
    conn = get_conn()
    ctx = default_org_context()
    row = repositories.candidates.get_candidate(conn, ctx, candidate_id)
    if not row:
        conn.close()
        raise HTTPException(404, f"Candidate {candidate_id} not found.")
    submitted = repositories.candidates.get_assessment_submission(conn, ctx, candidate_id) is not None
    decision = repositories.selections.find_for_candidate(conn, ctx, candidate_id, row["job_id"])
    reviews = open_review_requests(conn, ctx)
    outcome = shared_outcome(conn, ctx, candidate_id, decision)
    answers = [e["description"] for e in repositories.timeline.list_for_candidate(conn, ctx, candidate_id)
               if e["step_name"] == REVIEW_COMPLETED]
    conn.close()

    target = next((c for c in load_candidates_from_db(row["job_id"]) if c.id == candidate_id), None)
    jd = load_jd_for_job(row["job_id"])
    if not target or not jd:
        raise HTTPException(409, "This role has no requirements to explain a result against.")
    done = submitted or bool(target.assessment_skill_evidence)
    return {
        "candidate_id": candidate_id, "role_title": jd.title,
        **explanation.explain(target, jd, load_evaluation_criteria(), assessment_done=done),
        "decision_recorded": decision is not None,
        "outcome": outcome,
        "review_answer": answers[-1] if answers else None,
        "review_requested": any(r["candidate_id"] == candidate_id for r in reviews),
        "decided_by": "People make every decision. The score only orders applications for reading.",
    }


class ReviewRequestIn(BaseModel):
    reason: str = Field(..., min_length=10, max_length=1000)


class ReviewResolutionIn(BaseModel):
    outcome: str = Field(..., min_length=5, max_length=1000)


def open_review_requests(conn, ctx) -> List[Dict[str, Any]]:
    """Requests for human review with no completed review after them."""
    pending: Dict[str, Dict[str, Any]] = {}
    for r in repositories.timeline.list_by_steps(conn, ctx, (REVIEW_REQUESTED, REVIEW_COMPLETED)):
        if r["step_name"] == REVIEW_COMPLETED:
            pending.pop(r["candidate_id"], None)
        else:
            pending[r["candidate_id"]] = {"candidate_id": r["candidate_id"], "reason": r["description"],
                                          "requested_at": r["created_at"]}
    return list(pending.values())


@app.get("/review-requests")
def list_review_requests():
    conn = get_conn()
    rows = open_review_requests(conn, default_org_context())
    conn.close()
    return {"open": rows}


@app.post("/candidate/{candidate_id}/review-request")
def request_human_review(candidate_id: str, payload: ReviewRequestIn):
    """A candidate asks for a person to look again."""
    conn = get_conn()
    ctx = default_org_context()
    if not repositories.candidates.candidate_exists(conn, ctx, candidate_id):
        conn.close()
        raise HTTPException(404, f"Candidate {candidate_id} not found.")
    if any(r["candidate_id"] == candidate_id for r in open_review_requests(conn, ctx)):
        conn.close()
        raise HTTPException(409, "A review is already open for this application.")
    repositories.timeline.log_event(conn, ctx, candidate_id, REVIEW_REQUESTED, "Pending",
                                    payload.reason.strip(), actor=actors.candidate())
    conn.commit()
    conn.close()
    return {"status": "requested", "candidate_id": candidate_id}


@app.post("/candidate/{candidate_id}/review-request/resolve")
def resolve_human_review(candidate_id: str, payload: ReviewResolutionIn):
    """A recruiter records what the second look concluded."""
    conn = get_conn()
    ctx = default_org_context()
    if not any(r["candidate_id"] == candidate_id for r in open_review_requests(conn, ctx)):
        conn.close()
        raise HTTPException(404, "No open review request for this candidate.")
    repositories.timeline.log_event(conn, ctx, candidate_id, REVIEW_COMPLETED, "Complete",
                                    payload.outcome.strip())
    conn.commit()
    conn.close()
    return {"status": "completed", "candidate_id": candidate_id}


# Decide first: record a recruiter's own view before showing them the score, then
# see what they do when the score disagrees. People tend to follow a
# recommendation once they have seen it, and an override count cannot show that.
DECIDE_FIRST_PER_SIDE = 3
DECIDE_FIRST_MIN_DISAGREEMENTS = 10


class FirstChoiceIn(BaseModel):
    choice: Literal["ADVANCE", "DECLINE"]


class ChoiceOutcomeIn(BaseModel):
    outcome: Literal["KEPT", "MISSED_EVIDENCE", "TRUSTED_SCORE"]


@app.post("/job/{job_id}/decide-first")
def start_decide_first(job_id: str):
    """Start a round: a few applicants, in random order, with nothing to identify them.

    The response carries no candidate id, rank, score or recommendation. Sending
    them for the page to hide would leave them one click away in the browser.
    """
    conn = get_conn()
    ctx = default_org_context()
    job = find_job_row(conn, job_id)
    if not job:
        conn.close()
        raise HTTPException(404, "Job opening not found.")
    jd = load_jd_for_job(job["id"])
    records = load_candidate_records_dict()
    candidates = load_candidates_from_db(job["id"])
    ranked = rank_candidates(candidates, jd, load_evaluation_criteria()) if candidates else []
    if len(ranked) <= RECOMMENDED_TOP:
        conn.close()
        raise HTTPException(409, "This job needs more than %d applicants to have a cut-off." % RECOMMENDED_TOP)
    close_ids = close_call_ids(ranked)
    # Someone whose name is already known cannot be judged blind.
    ranked = [r for r in ranked if not records[r["candidate_id"]]["identity"]["identity_revealed"]]
    sides = [[r for r in ranked if (r["rank"] <= RECOMMENDED_TOP) == side and r["candidate_id"] not in close_ids]
             for side in (True, False)]
    if not all(sides):
        conn.close()
        raise HTTPException(409, "There are not enough anonymous applicants with clear scores for a round.")
    # At most one close call, in place of a clear one from either side.
    close = [r for r in ranked if r["candidate_id"] in close_ids]
    chosen = random.sample(close, min(1, len(close)))
    random.shuffle(sides)
    for side, wanted in zip(sides, (DECIDE_FIRST_PER_SIDE, DECIDE_FIRST_PER_SIDE - len(chosen))):
        chosen += random.sample(side, min(wanted, len(side)))
    random.shuffle(chosen)

    cases = []
    for i, r in enumerate(chosen):
        case_id = secrets.token_urlsafe(12)
        repositories.decide_first.add_case(conn, ctx, case_id, job["id"], r["candidate_id"], r["rank"],
                                           r["final_score"], r["rank"] <= RECOMMENDED_TOP,
                                           r["candidate_id"] in close_ids)
        rec = records[r["candidate_id"]]
        cases.append({
            "case_id": case_id,
            "label": "Applicant %s" % "ABCDEFGHIJ"[i],
            "skills": rec["skills"],
            "years_experience": rec["years_experience"],
            "evidence": rec["evidence_snippets"],
            "assessment_result": rec["assessment_score"],
        })
    conn.commit()
    conn.close()
    return {"job_title": jd.title, "required_skills": jd.required_skills,
            "min_experience": jd.min_experience, "cases": cases}


@app.post("/decide-first/{case_id}/choice")
def record_first_choice(case_id: str, payload: FirstChoiceIn):
    """Seal the recruiter's own choice, and only then show the score."""
    conn = get_conn()
    ctx = default_org_context()
    case = repositories.decide_first.get_case(conn, ctx, case_id)
    if not case:
        conn.close()
        raise HTTPException(404, "This round has ended. Start a new one.")
    if not repositories.decide_first.record_first_choice(conn, ctx, case_id, payload.choice):
        conn.close()
        raise HTTPException(409, "You already decided on this applicant.")
    conn.commit()
    conn.close()
    close_call = bool(case["close_call"])
    recommended = None if close_call else bool(case["ai_recommended"])
    return {
        "blind_label": "Candidate #%s" % case["candidate_id"].replace("C", ""),
        "rank": case["ai_rank"],
        "score": case["ai_score"],
        "ai_recommended": recommended,
        "close_call": close_call,
        "agreed": None if close_call else recommended == (payload.choice == repositories.decide_first.ADVANCE),
    }


@app.post("/decide-first/{case_id}/outcome")
def record_choice_outcome(case_id: str, payload: ChoiceOutcomeIn):
    """Record whether the score changed the recruiter's mind, and why."""
    conn = get_conn()
    ctx = default_org_context()
    if not repositories.decide_first.get_case(conn, ctx, case_id):
        conn.close()
        raise HTTPException(404, "This round has ended. Start a new one.")
    if not repositories.decide_first.record_outcome(conn, ctx, case_id, payload.outcome):
        conn.close()
        raise HTTPException(409, "There is no open disagreement for this applicant.")
    conn.commit()
    conn.close()
    return {"status": "recorded", "outcome": payload.outcome}


@app.get("/job/{job_id}/decide-first")
def decide_first_summary(job_id: str):
    """What recruiters did when the score disagreed with them. Names nobody."""
    conn = get_conn()
    job = find_job_row(conn, job_id)
    if not job:
        conn.close()
        raise HTTPException(404, "Job opening not found.")
    counts = repositories.decide_first.count_outcomes(conn, default_org_context(), job["id"])
    close_calls = repositories.decide_first.count_close_calls(conn, default_org_context(), job["id"])
    conn.close()
    kept, missed, trusted = (counts.get(k, 0) for k in ("KEPT", "MISSED_EVIDENCE", "TRUSTED_SCORE"))
    disagreed = kept + missed + trusted
    return {
        "decided": disagreed + counts.get("AGREED", 0), "disagreed": disagreed,
        "close_calls": close_calls,
        "kept": kept, "missed_evidence": missed, "trusted_score": trusted,
        "enough_to_judge": disagreed >= DECIDE_FIRST_MIN_DISAGREEMENTS,
        "minimum": DECIDE_FIRST_MIN_DISAGREEMENTS,
    }
