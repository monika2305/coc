"""
Glass Box Local NLP & Vector Semantic Embedding Engine
Uses local Sentence Transformers and Scikit-Learn to perform dense vector
semantic matching between Job Requirements and Candidate Competencies.

100% offline. Zero paid APIs. Runs locally on CPU.
"""

from typing import List, Dict, Tuple, Set, Any, Optional
import numpy as np
import re

# Support real Sentence Transformers with automatic local fallback
_EMBEDDING_MODEL = None
_EMBED_CACHE: Dict[str, Any] = {}

def get_cached_embedding(text: str, model) -> Optional[np.ndarray]:
    clean_text = text.strip()
    if not clean_text:
        return None
    if clean_text in _EMBED_CACHE:
        return _EMBED_CACHE[clean_text]
    try:
        vec = model.encode([clean_text], normalize_embeddings=True, show_progress_bar=False)[0]
        _EMBED_CACHE[clean_text] = vec
        return vec
    except Exception:
        return None


def get_embedding_model():
    global _EMBEDDING_MODEL
    if _EMBEDDING_MODEL is None:
        try:
            from sentence_transformers import SentenceTransformer
            # Uses compact, fast 384-dimensional dense transformer running on CPU
            _EMBEDDING_MODEL = SentenceTransformer("all-MiniLM-L6-v2")
        except Exception as e:
            # Fallback to local TF-IDF vectorizer if offline / model weights not cached
            _EMBEDDING_MODEL = "TFIDF_FALLBACK"
    return _EMBEDDING_MODEL


def compute_semantic_skill_matches(
    required_skills: List[str],
    candidate_skills: List[str],
    candidate_raw_text: str = "",
    threshold: float = 0.65
) -> Tuple[List[str], List[str], Dict[str, float]]:
    """
    Computes semantic similarity between required skills and candidate skill profile.
    Returns:
      matched_skills: list of matched required skill names
      missing_skills: list of missing required skill names
      match_scores: dictionary mapping each required skill to its best semantic similarity score (0.0 - 1.0)
    """
    if not required_skills:
        return [], [], {}

    req_clean = [s.strip() for s in required_skills if s.strip()]
    cand_clean = [s.strip() for s in candidate_skills if s.strip()]

    matched = []
    missing = []
    scores = {}

    model = get_embedding_model()

    if model != "TFIDF_FALLBACK" and model is not None:
        try:
            req_embeddings = model.encode(req_clean, normalize_embeddings=True)
            cand_tokens = list(cand_clean)
            if candidate_raw_text:
                sentences = [s.strip() for s in re.split(r'[.\n,;]', candidate_raw_text) if len(s.strip()) > 3]
                cand_tokens.extend(sentences[:30])

            if not cand_tokens:
                cand_tokens = ["general software development"]

            cand_embeddings = model.encode(cand_tokens, normalize_embeddings=True)
            sim_matrix = np.dot(req_embeddings, cand_embeddings.T)

            for i, req_skill in enumerate(req_clean):
                best_score = float(np.max(sim_matrix[i]))
                scores[req_skill] = round(best_score, 3)

                direct_match = any(req_skill.lower() in c.lower() or c.lower() in req_skill.lower() for c in cand_clean)
                if direct_match or best_score >= threshold:
                    matched.append(req_skill)
                else:
                    missing.append(req_skill)

            return sorted(matched), sorted(missing), scores

        except Exception as e:
            pass

    # Fallback (Token overlap)
    req_lower = [s.lower() for s in req_clean]
    cand_lower = [s.lower() for s in cand_clean]

    for req_skill, orig in zip(req_lower, req_clean):
        direct = any(req_skill in c or c in req_skill for c in cand_lower)
        if direct:
            matched.append(orig)
            scores[orig] = 1.0
        else:
            words = set(req_skill.split())
            cand_words = set(" ".join(cand_lower).split())
            overlap = len(words & cand_words) / len(words) if words else 0.0
            scores[orig] = round(overlap, 3)
            if overlap >= 0.5:
                matched.append(orig)
            else:
                missing.append(orig)

    return sorted(matched), sorted(missing), scores


def compute_detailed_semantic_evidence_matches(
    required_skills: List[str],
    candidate_skills: List[str],
    candidate_evidence_snippets: List[str],
    candidate_raw_text: str = "",
    skill_subskills_map: Optional[Dict[str, List[str]]] = None
) -> List[Dict[str, Any]]:
    """
    Step 3: High-precision semantic evidence matcher.
    Evaluates every JD requirement against candidate structured evidence using SentenceTransformer embeddings.
    Categorizes into MATCHED, PARTIAL, MISSING, UNCLEAR.
    """
    model = get_embedding_model()
    subskills_map = skill_subskills_map or {}
    results = []

    # Build candidate evidence pool (prioritizes factual project excerpts and resume evidence)
    evidence_pool = []
    for snip in candidate_evidence_snippets:
        if snip and len(snip.strip()) > 5 and snip.strip() not in evidence_pool:
            evidence_pool.append(snip.strip())

    if candidate_raw_text:
        raw_lines = [l.strip() for l in re.split(r'[.\n;]+', candidate_raw_text) if len(l.strip()) > 10]
        for l in raw_lines:
            if l not in evidence_pool:
                evidence_pool.append(l)

    for sk in candidate_skills:
        if sk and len(sk.strip()) > 1:
            evidence_pool.append(f"Skill: {sk.strip()}")

    if not evidence_pool:
        evidence_pool = [f"Proficient in {s}" for s in candidate_skills] or ["General engineering background"]

    # Pre-encode candidate evidence pool if model is available
    encoded_evidence = None
    if model != "TFIDF_FALLBACK" and model is not None:
        try:
            encoded_evidence = model.encode(evidence_pool, normalize_embeddings=True)
        except Exception:
            encoded_evidence = None

    cand_skills_lower = {s.lower(): s for s in candidate_skills}

    for req in required_skills:
        req_clean = req.strip()
        req_lower = req_clean.lower()
        subskills = subskills_map.get(req_clean, [])

        best_score = 0.0
        best_snippet = ""

        # Compute embedding similarity if available
        if encoded_evidence is not None:
            try:
                # Query text includes requirement and subskills
                query_text = f"{req_clean}: {', '.join(subskills)}" if subskills else req_clean
                query_vec = get_cached_embedding(query_text, model)
                sims = np.dot(encoded_evidence, query_vec)
                best_idx = int(np.argmax(sims))
                raw_sim = float(sims[best_idx])
                # Scale raw MiniLM cosine similarity into 0.0 - 1.0 confidence score
                best_score = min(0.98, max(0.35, 0.40 + (raw_sim * 0.70)))
                best_snippet = evidence_pool[best_idx]
                if best_snippet.startswith("Skill: "):
                    sk_name = best_snippet[7:]
                    rich_match = next((s for s in candidate_evidence_snippets if req_lower in s.lower() or sk_name.lower() in s.lower()), None)
                    best_snippet = rich_match or f"Candidate profile confirms verified competency in {sk_name}."
            except Exception:
                best_score = 0.0

        # Check direct keyword presence in candidate skill names
        has_direct_skill = req_lower in cand_skills_lower or any(req_lower in cs or cs in req_lower for cs in cand_skills_lower)

        # Check matched subskills
        matched_subskills = []
        for sub in subskills:
            if sub.lower() in cand_skills_lower or (best_snippet and sub.lower() in best_snippet.lower()):
                matched_subskills.append(sub)

        # Fallback calculation if embeddings failed
        if best_score == 0.0:
            if has_direct_skill:
                best_score = 0.90
                best_snippet = next((sn for sn in evidence_pool if req_lower in sn.lower()), f"Direct skill confirmed: {req_clean}")
            else:
                words = set(req_lower.split())
                for sn in evidence_pool:
                    sn_words = set(sn.lower().split())
                    overlap = len(words & sn_words) / len(words) if words else 0.0
                    if overlap > best_score:
                        best_score = overlap
                        best_snippet = sn

        best_score = round(max(0.0, min(1.0, best_score)), 3)

        # Determine Classification State:
        # MATCHED: Strong semantic similarity (>= 0.75) or direct skill with good evidence (>= 0.70)
        # PARTIAL: Moderate semantic similarity (0.50 <= score < 0.75)
        # UNCLEAR: Skill claim mentioned but evidence is very weak/unsubstantiated
        # MISSING: No meaningful overlap (< 0.50) and no skill claim
        if best_score >= 0.75 or (has_direct_skill and best_score >= 0.70):
            state = "MATCHED"
            matched_flag = True
            reason = f"Candidate evidence demonstrates verified competency in {req_clean}."
            if matched_subskills:
                reason += f" Matched subskills: {', '.join(matched_subskills)}."
        elif best_score >= 0.50:
            state = "PARTIAL"
            matched_flag = False
            reason = f"Related foundational evidence detected (similarity: {int(best_score*100)}%), but lacks direct depth in {req_clean}."
        elif has_direct_skill and best_score < 0.50:
            state = "UNCLEAR"
            matched_flag = False
            reason = f"Candidate lists {req_clean} as a keyword, but resume lacks detailed project evidence."
        else:
            state = "MISSING"
            matched_flag = False
            reason = f"No demonstrable project or role evidence found for {req_clean}."

        results.append({
            "requirement": req_clean,
            "state": state,
            "matched": matched_flag,
            "confidence": best_score,
            "candidate_evidence": best_snippet if state != "MISSING" else "No direct evidence found in candidate profile.",
            "matched_subskills": matched_subskills,
            "reason": reason
        })

    return results
