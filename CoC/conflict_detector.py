"""
GlassBox — Evidence Conflict Detector
Independent Cross-Source Evidence Corroboration Engine.

Compares structured evidence signals across:
- Resume Evidence (Claims, Project Excerpts, Skills)
- Role-Specific Technical Assessment (Objective Code, Domain Questions, Skill Scores)
- Structured Work Experience (Verified Chronology vs Resume Claims)
- Role Requirements (Semantic overlap vs Overreach)

Deterministic detection layer with neutral, auditable explanations.
Never changes candidate score or rank automatically.
"""

import sqlite3
import json
import re
from typing import List, Dict, Any, Optional

def init_evidence_conflicts_table(conn: sqlite3.Connection):
    """Initializes the persistent evidence_conflicts table in SQLite."""
    conn.execute("""
    CREATE TABLE IF NOT EXISTS evidence_conflicts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id TEXT NOT NULL,
        candidate_id TEXT NOT NULL,
        skill TEXT NOT NULL,
        source_a TEXT NOT NULL,
        source_b TEXT NOT NULL,
        evidence_a TEXT NOT NULL,
        evidence_b TEXT NOT NULL,
        conflict_type TEXT NOT NULL,
        severity TEXT NOT NULL,
        explanation TEXT NOT NULL,
        status TEXT DEFAULT 'OPEN',
        reviewer_notes TEXT,
        reviewed_by TEXT,
        reviewed_at TIMESTAMP,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(job_id, candidate_id, skill, conflict_type)
    );
    """)
    conn.commit()


def detect_evidence_conflicts_for_candidate(
    candidate_id: str,
    job_id: str,
    candidate_skills: List[str],
    evidence_snippets: List[str],
    assessment_skill_evidence: Dict[str, float],
    years_experience: float,
    raw_resume_text: Optional[str] = None,
    assessment_answers: Optional[List[Dict[str, Any]]] = None,
    job_required_skills: Optional[List[str]] = None
) -> List[Dict[str, Any]]:
    """
    Deterministically detects cross-source evidence conflicts for a candidate.
    """
    conflicts = []
    claimed_skills_lower = set(s.strip().lower() for s in candidate_skills)
    snippets_text = " ".join(evidence_snippets)
    full_text = f"{snippets_text} {raw_resume_text or ''}".lower()

    # 1. RESUME VS ASSESSMENT CONFLICTS
    for skill_name, test_score in (assessment_skill_evidence or {}).items():
        s_lower = skill_name.lower()
        has_resume_claim = any(s_lower in s or s in s_lower for s in claimed_skills_lower)
        
        matching_snippets = [
            snip for snip in evidence_snippets 
            if s_lower in snip.lower()
        ]
        evidence_a = matching_snippets[0] if matching_snippets else f"Candidate profile claims proficiency in {skill_name}."

        if has_resume_claim and test_score < 0.50:
            is_core_req = bool(job_required_skills and any(s_lower in r.lower() for r in job_required_skills))
            if test_score <= 0.35 and is_core_req:
                severity = "HIGH"
            elif test_score < 0.45 or is_core_req:
                severity = "MEDIUM"
            else:
                severity = "LOW"

            explanation = (
                f"Resume evidence indicates substantial {skill_name} proficiency ('{evidence_a[:100]}...'), "
                f"while role-specific technical assessment demonstrates limited corroborating competency "
                f"(scored {int(test_score * 100)}%). Human review recommended."
            )

            conflicts.append({
                "job_id": job_id,
                "candidate_id": candidate_id,
                "skill": skill_name,
                "source_a": "Resume Evidence",
                "source_b": "Technical Assessment",
                "evidence_a": evidence_a,
                "evidence_b": f"Assessment Score: {int(test_score * 100)}% on {skill_name} practical evaluation.",
                "conflict_type": "RESUME_VS_ASSESSMENT",
                "severity": severity,
                "explanation": explanation,
                "status": "OPEN"
            })

        elif not has_resume_claim and test_score >= 0.85:
            conflicts.append({
                "job_id": job_id,
                "candidate_id": candidate_id,
                "skill": skill_name,
                "source_a": "Resume Claims",
                "source_b": "Technical Assessment",
                "evidence_a": f"No explicit {skill_name} keyword claim in primary resume summary.",
                "evidence_b": f"Assessment Score: {int(test_score * 100)}% demonstrating verified competency.",
                "conflict_type": "ASSESSMENT_VS_RESUME",
                "severity": "LOW",
                "explanation": (
                    f"Assessment reveals strong objective competency in {skill_name} ({int(test_score * 100)}%), "
                    f"despite minimal explicit claims on the candidate resume."
                ),
                "status": "OPEN"
            })

    # 2. SEMANTIC OVERREACH
    if job_required_skills:
        for req in job_required_skills:
            req_lower = req.lower()
            if "kubernetes" in req_lower and "kubernetes" not in claimed_skills_lower:
                if "docker" in claimed_skills_lower or "container" in full_text:
                    conflicts.append({
                        "job_id": job_id,
                        "candidate_id": candidate_id,
                        "skill": "Kubernetes vs Docker",
                        "source_a": "Resume Evidence",
                        "source_b": "Role Requirement",
                        "evidence_a": "Candidate evidence demonstrates Docker containerization experience.",
                        "evidence_b": "Role specifies multi-node Kubernetes container orchestration.",
                        "conflict_type": "SEMANTIC_OVERREACH",
                        "severity": "MEDIUM",
                        "explanation": (
                            "Resume evidence demonstrates Docker container usage, but lacks explicit "
                            "Kubernetes orchestration / Helm evidence required by the role."
                        ),
                        "status": "OPEN"
                    })

    # 3. EXPERIENCE DISCREPANCY
    senior_matches = re.findall(r"(\d+)\+?\s*years?.*?lead|senior.*?(?:for|with)\s*(\d+)", full_text)
    if senior_matches:
        claimed_num = float(senior_matches[0][0] or senior_matches[0][1] or 0)
        if claimed_num > years_experience + 2.0 and years_experience > 0:
            conflicts.append({
                "job_id": job_id,
                "candidate_id": candidate_id,
                "skill": "Seniority / Relevant Duration",
                "source_a": "Resume Text Claims",
                "source_b": "Structured Experience Metric",
                "evidence_a": f"Text mentions {int(claimed_num)}+ years senior engineering experience.",
                "evidence_b": f"Verified chronological history reflects {years_experience:.1f} years total experience.",
                "conflict_type": "EXPERIENCE_DISCREPANCY",
                "severity": "MEDIUM",
                "explanation": (
                    f"Narrative text suggests {int(claimed_num)}+ years senior leadership, while "
                    f"structured chronology indicates {years_experience:.1f} years total relevant tenure."
                ),
                "status": "OPEN"
            })

    return conflicts


def sync_conflicts_to_db(conn: sqlite3.Connection, conflicts: List[Dict[str, Any]]):
    """Persists detected conflicts into the SQLite database without overwriting human reviewed statuses."""
    init_evidence_conflicts_table(conn)
    cursor = conn.cursor()
    for c in conflicts:
        existing = cursor.execute("""
            SELECT id, status FROM evidence_conflicts 
            WHERE job_id = ? AND candidate_id = ? AND skill = ? AND conflict_type = ?
        """, (c["job_id"], c["candidate_id"], c["skill"], c["conflict_type"])).fetchone()

        if existing:
            continue
        else:
            cursor.execute("""
                INSERT INTO evidence_conflicts 
                (job_id, candidate_id, skill, source_a, source_b, evidence_a, evidence_b, 
                 conflict_type, severity, explanation, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                c["job_id"], c["candidate_id"], c["skill"], c["source_a"], c["source_b"],
                c["evidence_a"], c["evidence_b"], c["conflict_type"], c["severity"],
                c["explanation"], c.get("status", "OPEN")
            ))
    conn.commit()


def get_candidate_conflicts_from_db(
    conn: sqlite3.Connection, 
    candidate_id: str, 
    job_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Retrieves all conflicts for a candidate from SQLite."""
    init_evidence_conflicts_table(conn)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    if job_id:
        rows = cursor.execute("""
            SELECT * FROM evidence_conflicts 
            WHERE candidate_id = ? AND (job_id = ? OR job_id = 'job_001')
            ORDER BY 
                CASE severity 
                    WHEN 'HIGH' THEN 1 
                    WHEN 'MEDIUM' THEN 2 
                    WHEN 'LOW' THEN 3 
                    ELSE 4 
                END, created_at DESC
        """, (candidate_id, job_id)).fetchall()
    else:
        rows = cursor.execute("""
            SELECT * FROM evidence_conflicts 
            WHERE candidate_id = ?
            ORDER BY 
                CASE severity 
                    WHEN 'HIGH' THEN 1 
                    WHEN 'MEDIUM' THEN 2 
                    WHEN 'LOW' THEN 3 
                    ELSE 4 
                END, created_at DESC
        """, (candidate_id,)).fetchall()

    return [dict(r) for r in rows]
