"""
Glass Box Deterministic Role-Specific Question Bank
Zero paid APIs. 100% offline. Maps confirmed job requirements to technical assessment questions.
"""

import random
from typing import List, Dict, Any

QUESTION_BANK: Dict[str, List[Dict[str, Any]]] = {
    "Python": [
        {
            "id": "py_01",
            "skill": "Python",
            "title": "Python Concurrency & Memory Model",
            "question": "When implementing an asynchronous I/O-bound microservice in Python 3.11+, which approach provides true concurrent execution without sub-process overhead?",
            "options": [
                "Utilizing `asyncio` event loops with non-blocking coroutines (`async`/`await`)",
                "Spawning standard `threading.Thread` workers with raw CPU-bound mathematical loops",
                "Invoking `sys.setswitchinterval(0)` inside synchronous functions",
                "Disabling the Global Interpreter Lock (GIL) via runtime monkeypatching"
            ],
            "correct_index": 0,
            "explanation": "`asyncio` provides cooperative multitasking via an event loop, ideal for I/O-bound tasks in Python without sub-process overhead."
        },
        {
            "id": "py_02",
            "skill": "Python",
            "title": "Python Generators & Memory Optimization",
            "question": "Which Python language construct is optimal for streaming and transforming multi-gigabyte log files without loading the entire payload into RAM?",
            "options": [
                "List comprehensions with nested dictionary unpacking",
                "Generator functions (`yield`) providing lazy evaluation iterators",
                "Recursive function calls with unbounded stack frames",
                "`json.loads()` applied directly to the raw socket buffer"
            ],
            "correct_index": 1,
            "explanation": "Generators produce items one at a time on demand using `yield`, keeping memory consumption constant $O(1)$ regardless of file size."
        }
    ],
    "React": [
        {
            "id": "react_01",
            "skill": "React",
            "title": "React Performance & Re-render Optimization",
            "question": "In a high-frequency trading dashboard with frequent state updates, how should expensive child component re-renders be prevented when passing callbacks?",
            "options": [
                "Wrap callbacks in `useCallback()` and memoize child components using `React.memo`",
                "Define all inline arrow functions directly in the JSX render tree",
                "Replace component state with un-tracked global window variables",
                "Invoke `forceUpdate()` unconditionally in parent `useEffect` hooks"
            ],
            "correct_index": 0,
            "explanation": "`useCallback` preserves function instance references between renders, allowing `React.memo` components to skip re-rendering when props have not changed."
        },
        {
            "id": "react_02",
            "skill": "React",
            "title": "React State Management & Effects",
            "question": "When synchronizing a React component with an external browser WebSocket connection, where should the event listener registration and cleanup occur?",
            "options": [
                "Directly in the component body before the return statement",
                "Inside a `useEffect` hook with a proper cleanup return function",
                "Inside a `useMemo` dependency array without a cleanup callback",
                "Within a custom CSS media query handler"
            ],
            "correct_index": 1,
            "explanation": "`useEffect` runs after paint and allows returning a cleanup callback to safely close WebSockets and remove event listeners upon unmounting."
        }
    ],
    "SQL": [
        {
            "id": "sql_01",
            "skill": "SQL",
            "title": "SQL Indexing & Query Optimization",
            "question": "Given a PostgreSQL table with 10M records queried frequently by `tenant_id` and `created_at DESC`, which indexing strategy is most efficient?",
            "options": [
                "A composite B-tree index on `(tenant_id, created_at DESC)`",
                "Two independent, un-ordered single-column indexes on each field",
                "A full-table Hash index on the primary key alone",
                "Disabling sequential scan flags on the entire database cluster"
            ],
            "correct_index": 0,
            "explanation": "A composite index on `(tenant_id, created_at DESC)` allows the query engine to filter by tenant and read matching records in pre-sorted order without sorting in memory."
        },
        {
            "id": "sql_02",
            "skill": "SQL",
            "title": "ACID Transactions & Isolation Levels",
            "question": "Which database isolation level prevents Non-Repeatable Reads while preventing Phantom Reads in standard relational transaction processing?",
            "options": [
                "Read Uncommitted",
                "Read Committed",
                "Serializable",
                "Write Only"
            ],
            "correct_index": 2,
            "explanation": "Serializable isolation provides the highest level of consistency, guaranteeing transactions execute as if strictly serial."
        }
    ],
    "FastAPI": [
        {
            "id": "fastapi_01",
            "skill": "FastAPI",
            "title": "FastAPI Dependency Injection & Concurrency",
            "question": "In FastAPI, what is the key difference between defining a route handler with `async def` versus standard `def`?",
            "options": [
                "`async def` runs on the main event loop (for non-blocking I/O), while `def` is offloaded to an external threadpool (for blocking code)",
                "`def` routes completely disable Pydantic schema validation",
                "`async def` routes cannot access database connection pools",
                "`def` routes are compiled directly into WebAssembly"
            ],
            "correct_index": 0,
            "explanation": "FastAPI executes `async def` directly on the event loop for asynchronous operations, whereas synchronous `def` endpoints are executed in a separate AnyIO worker threadpool."
        }
    ],
    "Cloud/AWS": [
        {
            "id": "aws_01",
            "skill": "Cloud/AWS",
            "title": "AWS Architecture & High Availability",
            "question": "What is the recommended AWS architecture for deploying a stateless containerized API with automatic horizontal autoscaling and multi-AZ resilience?",
            "options": [
                "AWS ECS Fargate or EKS behind an Application Load Balancer (ALB) across multiple Availability Zones",
                "A single EC2 `t2.micro` instance in a single public subnet without an Elastic IP",
                "Storing all application state inside local instance storage volumes (`/tmp`)",
                "Routing all incoming DNS requests directly to an S3 static bucket endpoint"
            ],
            "correct_index": 0,
            "explanation": "ECS Fargate / EKS behind an ALB distributed across multiple Availability Zones ensures stateless auto-scaling and zero single-point-of-failure redundancy."
        }
    ],
    "System Design": [
        {
            "id": "sys_01",
            "skill": "System Design",
            "title": "Distributed Caching & Cache Invalidation",
            "question": "When designing a distributed service handling 100k requests/second with a Cache-Aside (Lazy Loading) pattern with Redis, how do you mitigate the 'Cache Stampede' (Thundering Herd) problem?",
            "options": [
                "Implement distributed mutex locking / probabilistic early expiration (XFetch) or background cache warming",
                "Set all cache TTLs to 0 seconds so records are immediately evicted",
                "Direct all incoming requests unconditionally to the primary SQL database",
                "Increase the CPU clock speed of the client browser"
            ],
            "correct_index": 0,
            "explanation": "Mutex locks or probabilistic early recomputation (XFetch) prevent thousands of concurrent requests from hitting the database simultaneously when a key expires."
        }
    ],
    "Machine Learning": [
        {
            "id": "ml_01",
            "skill": "Machine Learning",
            "title": "Model Evaluation & Data Leakage",
            "question": "When evaluating an imbalanced binary classification model for high-risk fraud detection, which metric provides the most reliable evaluation of candidate threshold performance?",
            "options": [
                "Area Under the Precision-Recall Curve (PR-AUC) and Cost-Weighted Confusion Matrix",
                "Raw Accuracy on the un-stratified training dataset",
                "The number of epochs completed during training",
                "The total byte size of the saved `.onnx` weight file"
            ],
            "correct_index": 0,
            "explanation": "For heavily imbalanced datasets, PR-AUC and cost-weighted matrices reflect true performance on minority positive classes without distortion from majority negatives."
        }
    ],
    "Communication": [
        {
            "id": "comm_01",
            "skill": "Communication",
            "title": "Technical Cross-Functional Alignment",
            "question": "When proposing a major architectural migration to non-technical executive stakeholders, which communication approach is most effective?",
            "options": [
                "Frame technical debt and architectural improvements in terms of business impact, cost reduction, risk mitigation, and delivery velocity",
                "Present raw assembly instructions and compiler AST graphs without business context",
                "Perform the migration secretly during production hours without stakeholder awareness",
                "Refuse to answer questions regarding deployment timelines or ROI"
            ],
            "correct_index": 0,
            "explanation": "Effective technical communication links architectural decisions to tangible business outcomes, risk reduction, and operational velocity."
        }
    ]
}


def _shuffle_options(question: Dict[str, Any]) -> Dict[str, Any]:
    """Reorder a question's options, the same way every time.

    The bank lists the right answer first in most questions, so picking option
    one throughout used to score 100%. Seeding on the question id keeps the
    order identical when the question is shown and when it is scored.
    """
    order = list(range(len(question["options"])))
    random.Random("glassbox:" + question["question_id"]).shuffle(order)
    return {**question,
            "options": [question["options"][i] for i in order],
            "correct_index": order.index(question["correct_index"])}


def public_questions(questions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Questions as a candidate may see them: no answer and no explanation."""
    return [{k: q[k] for k in ("question_id", "skill", "title", "question", "options")}
            for q in questions]


def generate_assessment_for_jd(required_skills: List[str]) -> List[Dict[str, Any]]:
    """
    Deterministically generates a 5-8 question assessment matching confirmed job requirements.
    Zero external APIs.
    """
    questions = []
    seen_skills = set()

    for skill in required_skills:
        clean_skill = skill.strip()
        matched_bank_skill = None
        for bank_skill in QUESTION_BANK.keys():
            if clean_skill.lower() == bank_skill.lower() or bank_skill.lower() in clean_skill.lower() or clean_skill.lower() in bank_skill.lower():
                matched_bank_skill = bank_skill
                break

        if matched_bank_skill and matched_bank_skill not in seen_skills:
            seen_skills.add(matched_bank_skill)
            q_template = QUESTION_BANK[matched_bank_skill][0]
            questions.append({
                "question_id": q_template["id"],
                "skill": matched_bank_skill,
                "title": q_template["title"],
                "question": q_template["question"],
                "options": q_template["options"],
                "correct_index": q_template["correct_index"],
                "explanation": q_template["explanation"]
            })

    # If fewer than 5 questions, backfill from core software engineering bank
    if len(questions) < 5:
        for bank_skill, q_list in QUESTION_BANK.items():
            if bank_skill not in seen_skills:
                seen_skills.add(bank_skill)
                questions.append({
                    "question_id": q_list[0]["id"],
                    "skill": bank_skill,
                    "title": q_list[0]["title"],
                    "question": q_list[0]["question"],
                    "options": q_list[0]["options"],
                    "correct_index": q_list[0]["correct_index"],
                    "explanation": q_list[0]["explanation"]
                })
                if len(questions) >= 6:
                    break

    return [_shuffle_options(q) for q in questions[:8]]


def score_assessment_submission(
    questions: List[Dict[str, Any]],
    answers: Dict[str, int]
) -> Dict[str, Any]:
    """
    Evaluates candidate assessment answers deterministically.
    Returns overall score, question breakdown, and skill-level evidence.
    """
    if not questions:
        return {"overall_score": 0.0, "skill_scores": {}, "breakdown": []}

    correct_count = 0
    skill_totals: Dict[str, int] = {}
    skill_correct: Dict[str, int] = {}
    breakdown = []

    for q in questions:
        qid = q["question_id"]
        skill = q["skill"]
        selected = answers.get(qid, -1)
        is_correct = (selected == q["correct_index"])

        if is_correct:
            correct_count += 1

        skill_totals[skill] = skill_totals.get(skill, 0) + 1
        if is_correct:
            skill_correct[skill] = skill_correct.get(skill, 0) + 1

        breakdown.append({
            "question_id": qid,
            "skill": skill,
            "title": q["title"],
            "selected_index": selected,
            "correct_index": q["correct_index"],
            "is_correct": is_correct,
            "explanation": q["explanation"]
        })

    overall_score = round(correct_count / len(questions), 4) if questions else 0.0

    skill_scores = {}
    for skill, total in skill_totals.items():
        corr = skill_correct.get(skill, 0)
        skill_scores[skill] = round(corr / total, 2)

    return {
        "overall_score": overall_score,
        "correct_count": correct_count,
        "total_questions": len(questions),
        "skill_scores": skill_scores,
        "breakdown": breakdown
    }
