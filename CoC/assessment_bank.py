"""
Glass Box Deterministic Role-Specific Question Bank
Zero paid APIs. 100% offline. Maps confirmed job requirements to technical assessment questions.
"""

import random
from typing import List, Dict, Any, Optional

QUESTION_BANK: Dict[str, List[Dict[str, Any]]] = {
    "Python": [
        {
            "id": "py_01",
            "skill": "Python",
            "title": "Python Concurrency & Memory Model",
            "question": "A Python service must wait on thousands of slow network calls at once, inside a single process. Which approach fits best?",
            "options": [
                "Non-blocking coroutines on an `asyncio` event loop, using `async` and `await`",
                "One `multiprocessing` worker for each call, so that the GIL is never shared",
                "A plain `for` loop over the calls, with a short timeout set on each of them",
                "Ordinary blocking calls placed inside `async def` functions, without `await`"
            ],
            "correct_index": 0,
            "explanation": "While one coroutine waits on the network, the event loop runs the others. A process per call is far heavier, a plain loop waits for each call in turn, and blocking calls inside `async def` stop the whole loop."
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
            "question": "A React dashboard updates many times a second. Expensive child components re-render each time because they receive callback props. What prevents that?",
            "options": [
                "Wrap the callbacks in `useCallback` and the child components in `React.memo`",
                "Wrap the child components in `React.memo`, and leave the callbacks defined inline",
                "Move the callbacks into `useEffect`, so that they are created after each render",
                "Give each child a new `key` on every update, so that React can tell them apart"
            ],
            "correct_index": 0,
            "explanation": "`React.memo` skips a child whose props have not changed, and `useCallback` keeps the callback the same between renders. With inline callbacks the prop is new every time, so `React.memo` alone does not help."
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
                "Two separate B-tree indexes, on `tenant_id` and on `created_at`",
                "A composite B-tree index on `(created_at DESC, tenant_id)`",
                "A hash index on `tenant_id`, sorting in the query"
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
                "`async def` runs on the event loop, while `def` runs in a threadpool so that it cannot block the loop",
                "`async def` runs in a threadpool, while `def` runs on the event loop because it finishes sooner",
                "`async def` handles many requests at once, while `def` makes every other request wait for it to finish",
                "`async def` starts a new process for each request, while `def` shares one process between them all"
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
            "question": "A stateless containerized API on AWS must scale automatically and survive the loss of one Availability Zone. Which design does that?",
            "options": [
                "ECS Fargate or EKS across several Availability Zones, behind an Application Load Balancer",
                "ECS Fargate in one Availability Zone, with enough spare tasks to absorb a sudden rise in traffic",
                "One large EC2 instance with an Elastic IP, and a snapshot of its disk taken every hour",
                "EC2 instances in several Availability Zones, with each user's session kept on local disk"
            ],
            "correct_index": 0,
            "explanation": "Running in several zones behind a load balancer survives losing one zone and scales out. Spare tasks in one zone are lost with it, a single instance does not scale, and sessions on local disk are lost with the instance."
        }
    ],
    "System Design": [
        {
            "id": "sys_01",
            "skill": "System Design",
            "title": "Distributed Caching & Cache Invalidation",
            "question": "A popular Redis cache entry expires, and thousands of requests hit the database together to rebuild it. How do you prevent this 'cache stampede'?",
            "options": [
                "Let one request rebuild the entry behind a lock, or refresh it shortly before it expires",
                "Give every entry the same expiry time, so that the whole cache is always rebuilt together",
                "Shorten the expiry time, so that each rebuild has less out-of-date data to replace",
                "Add more Redis replicas, so that the expired entry can be read from another node"
            ],
            "correct_index": 0,
            "explanation": "A lock lets one request do the work, and an early refresh means the entry never goes missing. Shorter or identical expiry times cause more stampedes, and the entry expires on the replicas too."
        }
    ],
    "Machine Learning": [
        {
            "id": "ml_01",
            "skill": "Machine Learning",
            "title": "Model Evaluation & Data Leakage",
            "question": "Only 1 in 1,000 transactions is fraud. Which measure best shows how well a model finds fraud?",
            "options": [
                "Area under the precision-recall curve, measured on held-out data",
                "Accuracy, measured on held-out data with the same share of fraud",
                "Area under the precision-recall curve, measured on the training data",
                "Accuracy, measured after removing most of the normal transactions"
            ],
            "correct_index": 0,
            "explanation": "A model that never reports fraud would still be 99.9% accurate, so accuracy hides the failure. Precision and recall look at the rare cases, and only held-out data shows how the model does on new ones."
        }
    ],
    "Communication": [
        {
            "id": "comm_01",
            "skill": "Communication",
            "title": "Technical Cross-Functional Alignment",
            "question": "You need approval for a large technical migration from executives who are not engineers. Which approach works best?",
            "options": [
                "Explain what it changes for cost, risk and delivery dates, and what happens if it is not done",
                "Explain the new architecture in detail, so that they can judge the technical choices themselves",
                "Ask for approval first, and share the costs and risks once the work is far enough along to know them",
                "Present only the benefits, and answer questions about risk if someone in the meeting raises them"
            ],
            "correct_index": 0,
            "explanation": "Decision makers need the effect on the business, including the risks and the cost of doing nothing. Holding back the costs or risks damages trust when they come out."
        }
    ],
    "PyTorch": [
        {
            "id": "torch_01",
            "skill": "PyTorch",
            "title": "Training and Evaluation Modes",
            "question": "Validation results change every time you run the same trained PyTorch model on the same data. The model uses dropout. What is the most likely cause?",
            "options": [
                "model.eval() was not called, so dropout is still switching units off at random",
                "torch.no_grad() was not used, so the weights are being updated during validation",
                "The validation batch size is smaller than the batch size used in training",
                "The optimizer still holds momentum left over from the last training step"
            ],
            "correct_index": 0,
            "explanation": "Dropout stays active until model.eval() is called. torch.no_grad() only stops gradients being recorded; without an optimizer step the weights do not change."
        }
    ],
    "Natural Language Processing": [
        {
            "id": "nlp_01",
            "skill": "Natural Language Processing",
            "title": "Words a Model Has Not Seen",
            "question": "A text classifier meets many product names that never appeared in its training data. Which approach best lets it still use them?",
            "options": [
                "Subword tokenization, which splits an unknown word into smaller known pieces",
                "Lowercasing all of the text, so that fewer distinct words remain in the vocabulary",
                "Removing stop words, so that the product names stand out from the text",
                "Padding every sentence to the same length before the model is trained"
            ],
            "correct_index": 0,
            "explanation": "Subword methods such as BPE or WordPiece build unseen words from known pieces. The other steps leave an unknown word unknown."
        }
    ],
    "Model Deployment": [
        {
            "id": "deploy_01",
            "skill": "Model Deployment",
            "title": "Releasing a New Model Safely",
            "question": "A new model beats the current one in offline tests. What is the safest way to release it to users?",
            "options": [
                "Send it a small share of real traffic, and keep the old model ready to take over",
                "Replace the old model at a quiet time of day, and check the results the following week",
                "Release it to everyone, because offline tests already prove that it is better",
                "Run both models for everyone, and always show whichever answer is more confident"
            ],
            "correct_index": 0,
            "explanation": "Live data can differ from test data. A gradual release limits the harm if it does, and a ready fallback makes it quick to undo. Confidence is not correctness, so picking the more confident model proves nothing."
        }
    ],
    "ML Pipelines": [
        {
            "id": "mlpipe_01",
            "skill": "ML Pipelines",
            "title": "Training and Serving Differences",
            "question": "A model does well in training but poorly in production, although the incoming data looks similar. Features are computed by a notebook for training and by separate code for the live service. What should you check first?",
            "options": [
                "Whether the two pieces of code compute the same features from the same raw input",
                "Whether the model needs more layers to handle the traffic it receives in production",
                "Whether the training data should be shuffled again with a different random seed",
                "Whether the live service has enough memory to load the whole model at startup"
            ],
            "correct_index": 0,
            "explanation": "Two separate implementations often drift apart. This is called training-serving skew, and sharing one feature pipeline prevents it."
        }
    ],
    "Docker": [
        {
            "id": "docker_01",
            "skill": "Docker",
            "title": "Faster Image Builds",
            "question": "Every small code change makes a Docker build reinstall all dependencies. Which Dockerfile change fixes this?",
            "options": [
                "Copy the dependency file and install from it before copying the rest of the code",
                "Combine every instruction into a single RUN command at the very end of the Dockerfile",
                "Copy the code first, so that the installer can see every file that it might need",
                "Use the latest tag for the base image, so that every layer is always up to date"
            ],
            "correct_index": 0,
            "explanation": "Docker reuses a layer until something it depends on changes. Installing before copying the code keeps the dependency layer cached."
        }
    ],
    "Kubernetes": [
        {
            "id": "k8s_01",
            "skill": "Kubernetes",
            "title": "Readiness and Liveness",
            "question": "A Kubernetes pod needs 40 seconds to load data before it can answer requests, and users see errors during each rollout. What should be added?",
            "options": [
                "A readiness probe, so that traffic is sent only once the pod can answer",
                "A liveness probe with a 5-second limit, so that slow pods are restarted",
                "A higher CPU limit, so that the pod is scheduled on a larger node",
                "A second container in the pod, so that one can answer while the other loads"
            ],
            "correct_index": 0,
            "explanation": "A failing readiness probe keeps a pod out of the Service until it is ready. A short liveness probe would restart it before it ever finished loading."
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


def _bank_skill_for(skill: str) -> Optional[str]:
    """The question bank entry that covers a job's skill, if there is one."""
    wanted = skill.strip().lower()
    wanted = {"nlp": "natural language processing", "k8s": "kubernetes"}.get(wanted, wanted)
    for bank_skill in QUESTION_BANK:
        name = bank_skill.lower()
        # Part of a name counts ("AWS" for "Cloud/AWS"), but a letter or two does
        # not: "R" is inside "React".
        if wanted == name or name in wanted or (len(wanted) > 2 and wanted in name):
            return bank_skill
    return None


def assessment_coverage(required_skills: List[str]) -> Dict[str, List[str]]:
    """Where the test and the job differ: skills it never asks about, and extra ones it does."""
    covered = {_bank_skill_for(s) for s in required_skills}
    asked = [q["skill"] for q in generate_assessment_for_jd(required_skills)]
    return {"not_tested": [s for s in required_skills if _bank_skill_for(s) not in asked],
            "asked_instead": [s for s in asked if s not in covered]}


def generate_assessment_for_jd(required_skills: List[str]) -> List[Dict[str, Any]]:
    """
    Deterministically generates a 5-8 question assessment matching confirmed job requirements.
    Zero external APIs.
    """
    questions = []
    seen_skills = set()

    for skill in required_skills:
        matched_bank_skill = _bank_skill_for(skill)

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
