import json
import math
import numpy as np
from typing import Dict, List, Any, Tuple
from nlp_matcher import compute_detailed_semantic_evidence_matches

# =========================================================================
# INDEPENDENT HUMAN-VERIFIED GROUND TRUTH DATASET
# (Derived purely from human analysis of candidate project evidence & JD)
# =========================================================================

GROUND_TRUTH_REQUIREMENTS = [
    "Python", "React", "SQL", "FastAPI", 
    "Machine Learning", "System Design", "Cloud/AWS", "Communication"
]

CANDIDATE_GROUND_TRUTH = {
    "C01": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MATCHED", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C02": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MATCHED", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "PARTIAL"
    },
    "C03": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "PARTIAL", "System Design": "PARTIAL", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C04": {
        "Python": "MATCHED", "React": "MISSING", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "PARTIAL", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C05": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MISSING", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C06": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MISSING", "System Design": "PARTIAL", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C07": {
        "Python": "MATCHED", "React": "MISSING", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MISSING", "System Design": "PARTIAL", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C08": {
        "Python": "MISSING", "React": "MATCHED", "SQL": "PARTIAL", "FastAPI": "MISSING",
        "Machine Learning": "MISSING", "System Design": "PARTIAL", "Cloud/AWS": "PARTIAL", "Communication": "MATCHED"
    },
    "C09": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MATCHED", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C10": {
        "Python": "MATCHED", "React": "MISSING", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MISSING", "System Design": "PARTIAL", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C11": {
        "Python": "MATCHED", "React": "MISSING", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MISSING", "System Design": "MISSING", "Cloud/AWS": "MISSING", "Communication": "MATCHED"
    },
    "C12": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "PARTIAL",
        "Machine Learning": "MISSING", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C13": {
        "Python": "MATCHED", "React": "PARTIAL", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MATCHED", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C14": {
        "Python": "PARTIAL", "React": "MISSING", "SQL": "PARTIAL", "FastAPI": "MISSING",
        "Machine Learning": "MISSING", "System Design": "MISSING", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C15": {
        "Python": "MATCHED", "React": "MISSING", "SQL": "MATCHED", "FastAPI": "PARTIAL",
        "Machine Learning": "MATCHED", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C16": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MISSING", "System Design": "PARTIAL", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C17": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MATCHED", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C18": {
        "Python": "MISSING", "React": "MATCHED", "SQL": "MISSING", "FastAPI": "MISSING",
        "Machine Learning": "MISSING", "System Design": "MISSING", "Cloud/AWS": "MISSING", "Communication": "PARTIAL"
    },
    "C19": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "PARTIAL", "System Design": "PARTIAL", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    },
    "C20": {
        "Python": "MATCHED", "React": "MATCHED", "SQL": "MATCHED", "FastAPI": "MATCHED",
        "Machine Learning": "MATCHED", "System Design": "MATCHED", "Cloud/AWS": "MATCHED", "Communication": "MATCHED"
    }
}

RANKING_GROUND_TRUTH_RELEVANCE = {
    "C01": 3, "C09": 3, "C17": 3, "C20": 3, "C13": 2, "C02": 2, "C03": 2, "C05": 2,
    "C19": 2, "C16": 2, "C06": 2, "C04": 2, "C15": 2, "C12": 1, "C10": 1, "C07": 1,
    "C11": 1, "C08": 0, "C14": 0, "C18": 0
}


def evaluate_screening_system(candidates_data: List[Dict[str, Any]], required_skills: List[str]) -> Dict[str, Any]:
    labels = ["MATCHED", "PARTIAL", "MISSING"]
    label_to_idx = {l: i for i, l in enumerate(labels)}
    confusion_matrix = [[0, 0, 0], [0, 0, 0], [0, 0, 0]]
    
    tp = 0
    fp = 0
    tn = 0
    fn = 0
    
    total_predictions = 0
    correct_predictions = 0
    evaluation_records = []
    errors = []

    for cand in candidates_data:
        cid = cand["id"]
        gt_cand = CANDIDATE_GROUND_TRUTH.get(cid)
        if not gt_cand:
            continue
            
        cand_skills = cand.get("skills", [])
        cand_snippets = cand.get("evidence_snippets", [])
        
        # Run actual production NLP matcher
        matches = compute_detailed_semantic_evidence_matches(
            required_skills=required_skills,
            candidate_skills=cand_skills,
            candidate_evidence_snippets=cand_snippets
        )
        sem_matches = {m["requirement"]: m for m in matches}

        for req in required_skills:
            expected = gt_cand.get(req, "MISSING")
            pred_match = sem_matches.get(req, {})
            predicted = pred_match.get("state", "MATCHED" if pred_match.get("matched") else "PARTIAL")
            sim_score = pred_match.get("confidence", 0.5)
            evidence_text = pred_match.get("candidate_evidence", "")

            e_idx = label_to_idx.get(expected, 2)
            p_idx = label_to_idx.get(predicted, 2)
            confusion_matrix[e_idx][p_idx] += 1
            
            total_predictions += 1
            is_correct = (expected == predicted)
            if is_correct:
                correct_predictions += 1

            if expected == "MATCHED" and predicted == "MATCHED":
                tp += 1
            elif expected != "MATCHED" and predicted == "MATCHED":
                fp += 1
            elif expected != "MATCHED" and predicted != "MATCHED":
                tn += 1
            elif expected == "MATCHED" and predicted != "MATCHED":
                fn += 1

            rec = {
                "candidate_id": cid,
                "requirement": req,
                "expected": expected,
                "predicted": predicted,
                "similarity": round(float(sim_score), 3),
                "is_correct": is_correct,
                "evidence": evidence_text
            }
            evaluation_records.append(rec)

            if not is_correct:
                category = "semantic_overreach"
                if expected == "MISSING" and predicted == "MATCHED":
                    category = "semantic_overreach (false positive on missing skill)"
                elif expected == "PARTIAL" and predicted == "MATCHED":
                    category = "subskill_boundary_leniency (partial marked full)"
                elif expected == "MATCHED" and predicted in ["PARTIAL", "MISSING"]:
                    category = "insufficient_evidence_density (false negative on verified skill)"
                elif expected == "MISSING" and predicted == "PARTIAL":
                    category = "vocabulary_similarity_noise (partial overlap detected)"

                errors.append({
                    "candidate_id": cid,
                    "requirement": req,
                    "expected": expected,
                    "predicted": predicted,
                    "similarity": round(float(sim_score), 3),
                    "evidence": evidence_text,
                    "error_category": category
                })

    accuracy = correct_predictions / total_predictions if total_predictions > 0 else 0.0
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0.0
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    fnr = fn / (fn + tp) if (fn + tp) > 0 else 0.0

    precisions_per_class = []
    recalls_per_class = []
    f1_per_class = []
    
    for i in range(3):
        c_tp = confusion_matrix[i][i]
        c_fp = sum(confusion_matrix[j][i] for j in range(3) if j != i)
        c_fn = sum(confusion_matrix[i][j] for j in range(3) if j != i)
        
        c_prec = c_tp / (c_tp + c_fp) if (c_tp + c_fp) > 0 else 0.0
        c_rec = c_tp / (c_tp + c_fn) if (c_tp + c_fn) > 0 else 0.0
        c_f1 = 2 * (c_prec * c_rec) / (c_prec + c_rec) if (c_prec + c_rec) > 0 else 0.0
        
        precisions_per_class.append(c_prec)
        recalls_per_class.append(c_rec)
        f1_per_class.append(c_f1)

    macro_precision = float(np.mean(precisions_per_class))
    macro_recall = float(np.mean(recalls_per_class))
    macro_f1 = float(np.mean(f1_per_class))

    pattern_counts: Dict[str, int] = {}
    for err in errors:
        pat_key = f"{err['requirement']}: {err['error_category']}"
        pattern_counts[pat_key] = pattern_counts.get(pat_key, 0) + 1
    
    top_failure_patterns = [
        {"pattern": k, "occurrences": v, "recommended_action": f"Add negative constraint or subskill threshold for {k.split(':')[0]}"}
        for k, v in sorted(pattern_counts.items(), key=lambda x: x[1], reverse=True)[:5]
    ]

    return {
        "dataset_size": total_predictions,
        "candidates_evaluated": len(candidates_data),
        "requirements_evaluated": len(required_skills),
        "overall_accuracy_pct": round(accuracy * 100, 1),
        "binary_metrics": {
            "accuracy": round(accuracy, 4),
            "precision": round(precision, 4),
            "recall": round(recall, 4),
            "f1": round(f1, 4),
            "f1_score": round(f1, 4),
            "false_positive_rate": round(fpr, 4),
            "false_negative_rate": round(fnr, 4),
            "true_positives": tp,
            "false_positives": fp,
            "true_negatives": tn,
            "false_negatives": fn
        },
        "multiclass_metrics": {
            "macro_precision": round(macro_precision, 4),
            "macro_recall": round(macro_recall, 4),
            "macro_f1": round(macro_f1, 4),
            "per_class": {
                "MATCHED": {"precision": round(precisions_per_class[0], 4), "recall": round(recalls_per_class[0], 4), "f1": round(f1_per_class[0], 4)},
                "PARTIAL": {"precision": round(precisions_per_class[1], 4), "recall": round(recalls_per_class[1], 4), "f1": round(f1_per_class[1], 4)},
                "MISSING": {"precision": round(precisions_per_class[2], 4), "recall": round(recalls_per_class[2], 4), "f1": round(f1_per_class[2], 4)},
            }
        },
        "confusion_matrix": {
            "labels": labels,
            "matrix": confusion_matrix
        },
        "errors_count": len(errors),
        "errors": errors,
        "top_failure_patterns": top_failure_patterns,
        "benchmark_disclaimer": f"GlassBox achieved {accuracy*100:.1f}% overall 3-class accuracy (Binary F1: {f1*100:.1f}%) on our controlled evaluation benchmark of {total_predictions} candidate-requirement pairs across {len(candidates_data)} candidates."
    }


def evaluate_ranking_quality(ranked_candidate_ids: List[str]) -> Dict[str, Any]:
    k_list = [5, 10]
    results = {}
    
    ideal_relevance = sorted(RANKING_GROUND_TRUTH_RELEVANCE.values(), reverse=True)
    
    def dcg_at_k(rel_list: List[int], k: int) -> float:
        return sum(rel / math.log2(idx + 2) for idx, rel in enumerate(rel_list[:k]))

    for k in k_list:
        actual_rel = [RANKING_GROUND_TRUTH_RELEVANCE.get(cid, 0) for cid in ranked_candidate_ids[:k]]
        dcg = dcg_at_k(actual_rel, k)
        idcg = dcg_at_k(ideal_relevance, k)
        ndcg = dcg / idcg if idcg > 0 else 0.0
        
        top_k_relevant = sum(1 for r in actual_rel if r >= 2)
        precision_at_k = top_k_relevant / k
        
        total_relevant = sum(1 for r in RANKING_GROUND_TRUTH_RELEVANCE.values() if r >= 2)
        recall_at_k = top_k_relevant / total_relevant if total_relevant > 0 else 0.0

        results[f"ndcg_at_{k}"] = round(ndcg, 4)
        results[f"precision_at_{k}"] = round(precision_at_k, 4)
        results[f"recall_at_{k}"] = round(recall_at_k, 4)

    return results
