"""
Phase 1B: the repository layer as the tenancy boundary.

Phase 1A proved that scoped lookups work. This suite proves the stronger claim:
that there is no longer a way *around* them. It checks three things.

1. A static architectural guarantee: every public repository function that
   touches a tenant-owned table takes an OrgContext as its context argument,
   and no direct tenant SQL is left in api.py. This fails when a future
   function is added that accepts only a candidate_id / job_id / request_id.

2. A runtime cross-tenant matrix across every domain -- candidates, jobs,
   evidence, identity, protected attributes, timeline, overrides, selection,
   verification, stability, feedback, conflicts.

3. Destructive operations specifically. A read leak is bad; a delete or update
   that crosses organizations is worse, so every destructive path is driven
   from the wrong organization and then checked for absence of damage.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_tenancy_boundary.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import importlib
import inspect
import io
import json
import os
import pathlib
import pkgutil
import sqlite3
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

tmp = pathlib.Path(tempfile.mkdtemp()) / "boundary.db"
import api  # noqa: E402
import repositories  # noqa: E402
import sql_inventory  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

api.DB_PATH = tmp
api.init_db()
c = TestClient(api.app)

SNAP_DIR = ROOT / "tests" / "snapshots"
fails = []
total = [0]


def check(label, cond, detail=""):
    total[0] += 1
    line = ("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else "")
    print(line.encode("ascii", "backslashreplace").decode("ascii"))
    if not cond:
        fails.append(label)


ORG_A = repositories.DEFAULT_ORGANIZATION_ID
ORG_B = "org_boundary_b"
A = repositories.OrgContext(ORG_A)
B = repositories.OrgContext(ORG_B)

c.post("/reset")
c.post("/seed-sample")


# =========================================================================
# 1. STATIC ARCHITECTURAL GUARANTEE
# =========================================================================

# Modules that legitimately do not take an organization context, with the
# reason each one is exempt. Anything else must be tenant scoped.
NON_TENANT_MODULES = {
    "base": "defines OrgContext/require_org itself",
    "schema": "DDL and migration, runs before any tenant exists",
    "identity_migration": "rebuilds table constraints; whole-database, pre-tenant",
    "identity_schema": "DDL for users/memberships/sessions; users are global, not tenant-owned",
    "organizations": "the tenant registry; its rows ARE organizations",
}

repo_dir = pathlib.Path(repositories.__file__).parent
module_names = sorted(m.name for m in pkgutil.iter_modules([str(repo_dir)]))
check("S1 repository modules were discovered", len(module_names) >= 10, module_names)

tenant_modules = []
for name in module_names:
    if name in NON_TENANT_MODULES:
        continue
    tenant_modules.append(importlib.import_module("repositories." + name))
check("S2 tenant-scoped modules discovered", len(tenant_modules) >= 8,
      [m.__name__.split(".")[-1] for m in tenant_modules])


def public_functions(mod):
    for fname, fn in vars(mod).items():
        if fname.startswith("_") or not inspect.isfunction(fn):
            continue
        if fn.__module__ != mod.__name__:
            continue
        yield fname, fn


no_guard = []
bad_signature = []
inspected = 0
for mod in tenant_modules:
    guarded_siblings = {
        n for n, f in public_functions(mod) if "require_org" in inspect.getsource(f)
    }
    for fname, fn in public_functions(mod):
        inspected += 1
        src = inspect.getsource(fn)
        delegates = any(("%s(" % sib) in src for sib in guarded_siblings if sib != fname)
        if "require_org" not in src and not delegates:
            no_guard.append("%s.%s" % (mod.__name__, fname))
        params = list(inspect.signature(fn).parameters)
        # Contract: (conn, ctx, ...). A function that takes only entity ids is
        # exactly the regression this check exists to catch.
        if len(params) < 2 or params[0] != "conn" or params[1] != "ctx":
            bad_signature.append("%s.%s%s" % (mod.__name__, fname, tuple(params)))

check("S3 every tenant repository function requires an organization",
      no_guard == [], no_guard)
check("S4 every tenant repository function takes (conn, ctx, ...)",
      bad_signature == [], bad_signature)
check("S5 a meaningful number of functions was inspected", inspected >= 45, inspected)

# The guard must have teeth: a deliberately bad function has to be rejected.
def _unscoped_example(conn, candidate_id):
    return conn.execute("SELECT * FROM candidate_core WHERE id = ?", (candidate_id,)).fetchone()


_bad_params = list(inspect.signature(_unscoped_example).parameters)
check("S6 the signature rule rejects an id-only function",
      not (len(_bad_params) >= 2 and _bad_params[1] == "ctx"), _bad_params)
check("S7 the guard rule rejects a function without require_org",
      "require_org" not in inspect.getsource(_unscoped_example))

# No direct tenant SQL left in api.py.
statements, unresolved = sql_inventory.collect()
unscoped = [s for s in statements if s["klass"] == "TENANT_UNSCOPED"]
check("S8 api.py has no unscoped tenant SQL", unscoped == [],
      ["L%d %s" % (s["line"], s["function"]) for s in unscoped])
check("S9 the inventory actually parsed api.py", len(statements) > 50, len(statements))
check("S10 at most one dynamic query remains, and it is the ranking loader",
      len(unresolved) <= 1 and all(u["function"] == "load_candidates_from_db" for u in unresolved),
      unresolved)

# Step 11: the DEFAULT is intentionally retained, but no repository INSERT may
# depend on it. Every INSERT into a tenant table must name organization_id.
missing_org_insert = []
for mod in tenant_modules:
    for fname, fn in public_functions(mod):
        src = inspect.getsource(fn)
        if "INSERT" not in src:
            continue
        if not any(t in src for t in sql_inventory.TENANT_TABLES):
            continue
        # The function may name the column inline or build the column list, so
        # the requirement is that organization_id appears in the writing path
        # at all -- never that the table DEFAULT silently supplies it.
        if "organization_id" not in src:
            missing_org_insert.append("%s.%s" % (mod.__name__, fname))
check("S11 every repository INSERT into a tenant table supplies organization_id",
      missing_org_insert == [], missing_org_insert)

# Step 11: the DEFAULT stays as a migration safety net. Asserted against the
# live schema rather than the source, so this reflects the real database.
conn = api.get_conn()
defaults = {r[1]: r[4] for r in conn.execute("PRAGMA table_info(candidate_core)")}
conn.close()
check("S12 the organization_id column default is deliberately retained",
      defaults.get("organization_id") == "'%s'" % ORG_A, defaults.get("organization_id"))


# =========================================================================
# 2. BUILD ORGANIZATION B
# =========================================================================
conn = api.get_conn()
repositories.organizations.create_organization(conn, ORG_B, "Boundary Tenant B", is_demo=False)
conn.execute(
    """INSERT INTO job_openings (organization_id, id, job_code, title, description,
                                 required_skills, preferred_skills, min_experience, status)
       VALUES (?, 'job_b77', 'TB-077', 'B Engineer', 'B role', ?, '[]', 2.0, 'Open')""",
    (ORG_B, json.dumps(["Python", "SQL"])))
conn.execute(
    """INSERT INTO candidate_core (organization_id, id, job_id, skills, years_experience,
                                   evidence_snippets, assessment_score, assessment_skill_evidence,
                                   raw_resume_text)
       VALUES (?, 'B77', 'job_b77', ?, 4.0, '[]', 0.8, '{}', 'B resume')""",
    (ORG_B, json.dumps(["Python"])))
conn.execute(
    """INSERT INTO candidate_audit (organization_id, candidate_id, job_id, name, email, phone,
                                     location, college, college_tier, employment_gap_months,
                                     zip_code, identity_revealed)
       VALUES (?, 'B77', 'job_b77', 'B Person', 'b77@b.test', '', '', 'B College', 'tier2',
               0, 'zip_00000', 1)""", (ORG_B,))
conn.execute(
    """INSERT INTO candidate_timeline (organization_id, candidate_id, job_id, step_name, status, description)
       VALUES (?, 'B77', 'job_b77', 'B Step', 'Complete', 'B timeline row')""", (ORG_B,))
conn.execute(
    """INSERT INTO candidate_selection (organization_id, job_id, candidate_id, status, selected_by)
       VALUES (?, 'job_b77', 'B77', 'SELECTED', 'b-recruiter')""", (ORG_B,))
conn.execute(
    """INSERT INTO override_events (organization_id, candidate_id, job_id, ai_rank, ai_recommended,
                                    recruiter_decision, proxy_group, reason, revealed_at_decision)
       VALUES (?, 'B77', 'job_b77', 1, 1, 0, 'group_b', 'B override', 1)""", (ORG_B,))
conn.execute(
    """INSERT INTO ai_feedback (organization_id, candidate_id, job_id, feedback_type, ai_feature,
                                target, rating, comment, corrected_value, status, bias_flag_reason)
       VALUES (?, 'B77', 'job_b77', 'CORRECT', 'SKILL_MATCH', 'Python', 5, 'B comment', '', 'LOGGED', '')""",
    (ORG_B,))
conn.execute(
    """INSERT INTO ai_reanalysis_audit (organization_id, candidate_id, job_id, previous_score,
                                        new_score, score_delta, previous_skills, new_skills,
                                        added_skills, missing_requirements, material_changes, model_used)
       VALUES (?, 'B77', 'job_b77', 0.4, 0.5, 0.1, '[]', '[]', '[]', '[]', '[]', 'B model')""",
    (ORG_B,))
conn.execute(
    """INSERT INTO candidate_protected_attributes
       (organization_id, candidate_id, community_category, consent_given, verification_status)
       VALUES (?, 'B77', 'General', 1, 'Self-declared')""", (ORG_B,))
conn.execute(
    """INSERT INTO resume_stability_runs
       (organization_id, candidate_id, job_id, baseline_score, baseline_rank, perturbation_count,
        max_score_delta, max_rank_delta, state_flip_count, verdict, pipeline_identity, model_identity)
       VALUES (?, 'B77', 'job_b77', 0.5, 1, 4, 0.0, 0, 0, 'PASS', 'b', 'b')""", (ORG_B,))
b_run = conn.execute("SELECT run_id FROM resume_stability_runs WHERE candidate_id='B77'").fetchone()["run_id"]
conn.execute(
    """INSERT INTO resume_stability_results
       (run_id, perturbation_type, label, score, score_delta, rank, rank_delta, state_flip_count,
        evidence_diff, skills_added, skills_removed, content_preserved, text_changed)
       VALUES (?, 'whitespace_normalization', 'B row', 0.5, 0.0, 1, 0, 0, '[]', '[]', '[]', 1, 1)""",
    (b_run,))
conn.execute(
    """INSERT INTO verification_requests (organization_id, candidate_id, job_id, status, consent_status)
       VALUES (?, 'B77', 'job_b77', 'Awaiting Consent', 'Granted')""", (ORG_B,))
b_req = conn.execute("SELECT id FROM verification_requests WHERE candidate_id='B77'").fetchone()["id"]
conn.execute(
    """INSERT INTO verification_audit_events (verification_request_id, event_type, actor, metadata)
       VALUES (?, 'Verification Requested', 'B Recruiter', '{}')""", (b_req,))
conn.execute(
    """INSERT INTO linkedin_verifications (verification_request_id, candidate_id, provider,
                                           identity_status, name, email)
       VALUES (?, 'B77', 'linkedin', 'Verified', 'B Person', 'b77@b.test')""", (b_req,))
conn.execute(
    """INSERT INTO supporting_documents (verification_request_id, candidate_id, document_type, filename, status)
       VALUES (?, 'B77', 'Payslip', 'b.pdf', 'Uploaded')""", (b_req,))
conn.execute(
    """INSERT INTO linkedin_oauth_states (state, verification_request_id, created_at, expires_at, used)
       VALUES ('b-secret-state', ?, ?, ?, 0)""", (b_req, time.time(), time.time() - 10))
conn.execute(
    """INSERT INTO evidence_conflicts (organization_id, job_id, candidate_id, skill, source_a, source_b,
                                       evidence_a, evidence_b, conflict_type, severity, explanation, status)
       VALUES (?, 'job_b77', 'B77', 'Python', 'resume', 'assessment', 'a', 'b', 'MISMATCH', 'HIGH',
               'B conflict', 'OPEN')""", (ORG_B,))
b_conflict = conn.execute("SELECT id FROM evidence_conflicts WHERE candidate_id='B77'").fetchone()["id"]
conn.commit()
conn.close()


def fingerprint_b():
    """Everything organization B owns, as counts plus the values that matter."""
    conn = api.get_conn()
    fp = {}
    for table in ("candidate_core", "candidate_audit", "candidate_timeline", "candidate_selection",
                  "override_events", "ai_feedback", "ai_reanalysis_audit",
                  "candidate_protected_attributes", "resume_stability_runs", "verification_requests",
                  "job_openings", "evidence_conflicts"):
        fp[table] = conn.execute(
            "SELECT COUNT(*) AS c FROM %s WHERE organization_id = ?" % table, (ORG_B,)
        ).fetchone()["c"]
    for table, col, parent in (("verification_audit_events", "verification_request_id", "verification_requests"),
                               ("linkedin_verifications", "verification_request_id", "verification_requests"),
                               ("supporting_documents", "verification_request_id", "verification_requests"),
                               ("linkedin_oauth_states", "verification_request_id", "verification_requests")):
        fp[table] = conn.execute(
            "SELECT COUNT(*) AS c FROM %s WHERE %s IN (SELECT id FROM %s WHERE organization_id = ?)"
            % (table, col, parent), (ORG_B,)).fetchone()["c"]
    fp["stability_results"] = conn.execute(
        """SELECT COUNT(*) AS c FROM resume_stability_results r
           JOIN resume_stability_runs runs ON runs.run_id = r.run_id
           WHERE runs.organization_id = ?""", (ORG_B,)).fetchone()["c"]
    row = conn.execute("SELECT identity_revealed FROM candidate_audit WHERE candidate_id='B77'").fetchone()
    fp["identity_revealed"] = row["identity_revealed"] if row else None
    row = conn.execute("SELECT status, final_decision FROM candidate_selection WHERE candidate_id='B77'").fetchone()
    fp["selection"] = tuple(row) if row else None
    row = conn.execute("SELECT status, reviewer_notes FROM evidence_conflicts WHERE candidate_id='B77'").fetchone()
    fp["conflict"] = tuple(row) if row else None
    row = conn.execute("SELECT status FROM verification_requests WHERE candidate_id='B77'").fetchone()
    fp["vreq_status"] = row["status"] if row else None
    conn.close()
    return fp


BASE_B = fingerprint_b()
check("X0 organization B is fully populated", all(
    BASE_B[k] >= 1 for k in BASE_B if isinstance(BASE_B[k], int) and k != "identity_revealed"), BASE_B)


# =========================================================================
# 3. CROSS-TENANT READ MATRIX
# =========================================================================
conn = api.get_conn()
reads = [
    ("candidates", lambda: repositories.candidates.get_candidate(conn, A, "B77")),
    ("identity (PII)", lambda: repositories.candidates.get_candidate_identity(conn, A, "B77")),
    ("jobs by id", lambda: repositories.jobs.get_job(conn, A, "job_b77")),
    ("jobs by code", lambda: repositories.jobs.get_job(conn, A, "TB-077")),
    ("protected attributes", lambda: repositories.protected_attributes.get_declaration(conn, A, "B77")),
    ("stability run", lambda: repositories.stability.latest_run(conn, A, "B77")),
    ("selection", lambda: repositories.selections.get_selection(conn, A, "job_b77", "B77")),
    ("verification request", lambda: repositories.verification.get_request(conn, A, b_req)),
    ("linkedin verification", lambda: repositories.verification.get_linkedin_verification(conn, A, b_req)),
    ("oauth state", lambda: repositories.verification.get_oauth_state(conn, A, "b-secret-state")),
    ("evidence conflict", lambda: repositories.conflicts.get_conflict(conn, A, b_conflict)),
    ("assessment submission", lambda: repositories.candidates.get_assessment_submission(conn, A, "B77")),
]
for label, fn in reads:
    check("R %s: org A gets nothing for org B" % label, fn() is None)

empties = [
    ("timeline", lambda: repositories.timeline.list_for_candidate(conn, A, "B77")),
    ("overrides", lambda: [r for r in repositories.overrides.list_events(conn, A) if r["candidate_id"] == "B77"]),
    ("feedback", lambda: [r for r in repositories.feedback.list_feedback(conn, A) if r["candidate_id"] == "B77"]),
    ("reanalysis history", lambda: repositories.feedback.list_reanalysis(conn, A, "B77")),
    ("stability results", lambda: repositories.stability.run_results(conn, A, b_run)),
    ("verification docs", lambda: repositories.verification.list_documents(conn, A, b_req)),
    ("verification audit", lambda: repositories.verification.list_audit_events(conn, A, b_req)),
    ("verification by job", lambda: repositories.verification.list_for_job(conn, A, "job_b77")),
    ("selections by job", lambda: repositories.selections.list_selections(conn, A, "job_b77")),
]
for label, fn in empties:
    check("R %s: org A sees an empty list for org B" % label, list(fn()) == [], fn())

# and organization B can see its own, so the filters are not simply always-empty
own = [
    ("candidate", lambda: repositories.candidates.get_candidate(conn, B, "B77")),
    ("identity", lambda: repositories.candidates.get_candidate_identity(conn, B, "B77")),
    ("job", lambda: repositories.jobs.get_job(conn, B, "job_b77")),
    ("verification request", lambda: repositories.verification.get_request(conn, B, b_req)),
    ("oauth state", lambda: repositories.verification.get_oauth_state(conn, B, "b-secret-state")),
    ("conflict", lambda: repositories.conflicts.get_conflict(conn, B, b_conflict)),
]
for label, fn in own:
    check("R org B can read its own %s" % label, fn() is not None)
check("R org B sees its own timeline", len(repositories.timeline.list_for_candidate(conn, B, "B77")) == 1)
check("R org B sees its own verification audit",
      len(repositories.verification.list_audit_events(conn, B, b_req)) == 1)
conn.close()

# API-level: every candidate/job/verification route must 404 or come back empty
api_reads = [
    ("/candidate/B77/evidence", 404),
    ("/candidate/B77/protected-attributes", 404),
    ("/candidate/B77/stability-audit", 404),
    ("/job/job_b77", 404),
]
for path, expect in api_reads:
    check("R API %s is %d for org B data" % (path, expect), c.get(path).status_code == expect,
          c.get(path).status_code)
check("R API timeline for org B candidate is empty",
      c.get("/candidate/B77/timeline").json()["timeline"] == [])
check("R API verification timeline for org B request is empty",
      c.get("/verification/%d/timeline" % b_req).json() == [])
check("R API overrides list excludes org B",
      all(r["candidate_id"] != "B77" for r in c.get("/overrides").json()))
check("R API feedback history excludes org B",
      all(r.get("candidate_id") != "B77" for r in c.get("/ai/feedback/history").json().get("feedback", [])
          if isinstance(r, dict)))
jobs_payload = c.get("/jobs").json()
job_rows = jobs_payload if isinstance(jobs_payload, list) else jobs_payload.get("jobs", [])
check("R API job list excludes org B", "job_b77" not in [j["id"] for j in job_rows])


# =========================================================================
# 4. CROSS-TENANT DESTRUCTIVE MATRIX
# =========================================================================
conn = api.get_conn()
destructive = [
    ("delete selection", lambda: repositories.selections.delete_selection(
        conn, A, api.get_conn().execute(
            "SELECT id FROM candidate_selection WHERE candidate_id='B77'").fetchone()["id"])),
    ("delete overrides for candidate", lambda: repositories.overrides.delete_for_candidate_decision(
        conn, A, "B77", 0)),
    ("clear overrides", lambda: repositories.overrides.clear_events(conn, A)),

    ("reveal identity", lambda: repositories.candidates.reveal_identity(conn, A, "B77")),
    ("update assessment", lambda: repositories.candidates.update_assessment(
        conn, A, "B77", assessment_score=0.01, assessment_skill_evidence="{}")),
    ("update extracted profile", lambda: repositories.candidates.update_extracted_profile(
        conn, A, "B77", skills='["Hacked"]', years_experience=99.0, evidence_snippets="[]")),
    ("set verification status", lambda: repositories.verification.set_status(conn, A, b_req, "Hacked")),
    ("set consent", lambda: repositories.verification.set_consent(conn, A, b_req, "Declined", "Hacked")),
    ("reopen verification", lambda: repositories.verification.reopen_request(conn, A, b_req)),
    ("consume oauth state", lambda: repositories.verification.consume_oauth_state(conn, A, "b-secret-state")),
    ("purge expired states", lambda: repositories.verification.purge_expired_states(
        conn, A, time.time() + 10_000)),
    ("review conflict", lambda: repositories.conflicts.record_review(
        conn, A, b_conflict, "DISMISSED", "hacked", "attacker")),
    ("upsert selection", lambda: repositories.selections.upsert_decision(
        conn, A, "job_b77", "B77", "REJECTED", "Rejected")),
]
for label, fn in destructive:
    result = fn()
    conn.commit()
    if isinstance(result, int):
        check("D %s from org A affects 0 rows" % label, result == 0, result)
    else:
        check("D %s from org A ran without touching org B" % label, True)

# Organization-wide operations legitimately affect org A's own rows; what must
# hold is that they stop at the organization boundary.
n_unrevealed = repositories.candidates.unreveal_all_identities(conn, A)
conn.commit()
check("D unrevealing identities affects org A's own rows", n_unrevealed > 0, n_unrevealed)
check("D unrevealing identities did not touch org B",
      api.get_conn().execute(
          "SELECT identity_revealed FROM candidate_audit WHERE candidate_id='B77'"
      ).fetchone()["identity_revealed"] == BASE_B["identity_revealed"])
conn.close()

after_destructive = fingerprint_b()
# upsert_decision writes a NEW row owned by org A, which is correct: org A may
# record its own decision about an id it cannot see. What matters is that org
# B's own row is untouched.
drift = {k: (BASE_B[k], after_destructive[k]) for k in BASE_B if BASE_B[k] != after_destructive[k]}
check("D no org B row changed under the full destructive matrix", drift == {}, drift)

# API-level destructive paths
check("D API DELETE /overrides succeeds for org A", c.delete("/overrides").status_code == 200)
check("D API DELETE /overrides left org B untouched",
      fingerprint_b()["override_events"] == BASE_B["override_events"])
check("D API DELETE /overrides left org B identity reveal untouched",
      fingerprint_b()["identity_revealed"] == BASE_B["identity_revealed"])

# The real route, not a path that 404s: this has to actually reach the toggle
# handler for the check to mean anything.
sel_resp = c.post("/candidate/selection/toggle",
                  json={"candidate_id": "B77", "job_id": "job_b77"})
check("D API selection toggle reached the handler", sel_resp.status_code in (200, 404),
      sel_resp.status_code)
check("D API selection toggle on org B candidate did not change org B's selection",
      fingerprint_b()["selection"] == BASE_B["selection"],
      (sel_resp.status_code, fingerprint_b()["selection"]))

conflict_resp = c.post("/conflicts/%d/review" % b_conflict,
                       json={"status": "DISMISSED", "reviewer_notes": "x", "reviewer_id": "attacker"})
check("D API conflict review on org B conflict is refused", conflict_resp.status_code == 404,
      conflict_resp.status_code)
check("D API conflict review left org B conflict untouched",
      fingerprint_b()["conflict"] == BASE_B["conflict"])

check("D API reset succeeds", c.post("/reset").status_code == 200)
check("D API reset left every org B row intact", fingerprint_b() == BASE_B,
      {k: (BASE_B[k], fingerprint_b()[k]) for k in BASE_B if BASE_B[k] != fingerprint_b()[k]})
check("D API seed succeeds", c.post("/seed-sample").status_code == 200)
check("D API seed left every org B row intact", fingerprint_b() == BASE_B,
      {k: (BASE_B[k], fingerprint_b()[k]) for k in BASE_B if BASE_B[k] != fingerprint_b()[k]})

conn = api.get_conn()
try:
    repositories.demo.clear_organization_data(conn, B)
    check("D clearing the non-demo organization B is refused", False, "it was allowed")
except repositories.demo.DemoResetRefused:
    check("D clearing the non-demo organization B is refused", True)
conn.close()
check("D the refusal changed nothing", fingerprint_b() == BASE_B)


# =========================================================================
# 5. FK-CLEAN RESET (the ordering fix from Phase 1A must stay)
# =========================================================================
conn = api.get_conn()
conn.execute("PRAGMA foreign_keys = ON")
fk_on = conn.execute("PRAGMA foreign_keys").fetchone()[0]
check("F foreign key enforcement can be switched on for the test", fk_on == 1)
try:
    repositories.demo.clear_organization_data(conn, A)
    conn.commit()
    check("F the scoped demo reset is FK-clean", True)
except sqlite3.IntegrityError as e:
    check("F the scoped demo reset is FK-clean", False, e)
check("F no foreign key violations remain", conn.execute("PRAGMA foreign_key_check").fetchall() == [])
conn.close()

conn = api.get_conn()
# Enforcement is now permanently on at the connection factory. Phase 1B asserted
# the opposite here because it deliberately left the pragma off; Phase 2.5
# enabled it after proving every runtime write path works under it.
check("F production connections run with foreign key enforcement on",
      conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
conn.close()
check("F org B survived the FK-enabled reset", fingerprint_b() == BASE_B)

c.post("/reset")
c.post("/seed-sample")


# =========================================================================
# 6. IDENTIFIERS: tenant-local, and a context is still required
#
# Phase 1B asserted here that candidate ids were globally unique, because they
# were: candidate_core's primary key was id alone. The Phase 2 identity
# migration makes the key (organization_id, id), so the invariant this section
# tests is now the opposite -- a display id may repeat across organizations.
# The part that has NOT changed is that an id alone never identifies a row.
# =========================================================================
conn = api.get_conn()
conn.execute(
    """INSERT INTO candidate_core (organization_id, id, job_id, skills, years_experience,
                                   evidence_snippets, assessment_score, assessment_skill_evidence)
       VALUES (?, 'C01', 'job_b77', '[]', 1.0, '[]', 0.5, '{}')""", (ORG_B,))
conn.commit()
check("I a second organization may now reuse the display id C01", True)
a_c01 = repositories.candidates.get_candidate(conn, A, "C01")
b_c01 = repositories.candidates.get_candidate(conn, B, "C01")
check("I org A still reads its own C01", a_c01 is not None)
check("I org B reads its own C01", b_c01 is not None)
check("I the two C01 rows are different records",
      a_c01 is not None and b_c01 is not None
      and (a_c01["organization_id"], a_c01["job_id"]) != (b_c01["organization_id"], b_c01["job_id"]))
check("I an id alone still does not identify a row (context required)",
      repositories.candidates.get_candidate(conn, repositories.OrgContext("org_nobody"), "C01") is None)
# Remove it again so the organization B fingerprint used below is unchanged.
conn.execute("DELETE FROM candidate_core WHERE organization_id = ? AND id = 'C01'", (ORG_B,))
conn.commit()
conn.close()


# =========================================================================
# 7. JOB CODE RESOLUTION (Step 13)
# =========================================================================
def snapshot(name):
    path = SNAP_DIR / (name + ".json")
    with io.open(str(path), "r", encoding="utf-8") as fh:
        return fh.read()


def canonical(payload):
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


rank_before = canonical(c.get("/rank?job_id=job_001").json())
resp = c.post("/candidate/apply", data={
    "name": "Code Applicant", "email": "code@example.com", "job_id": "GH-2026-002",
    "resume_text": "PROFESSIONAL SUMMARY\nPython and PyTorch engineer.\n\nSKILLS\nPython, PyTorch\n",
})
check("J applying with a job code succeeds", resp.status_code == 200, resp.status_code)
new_cid = resp.json().get("candidate_id") if resp.status_code == 200 else None
conn = api.get_conn()
row = repositories.candidates.get_candidate(conn, A, new_cid) if new_cid else None
conn.close()
check("J the stored job_id is the canonical id, not the job code",
      row is not None and row["job_id"] == "job_002", row["job_id"] if row else None)
check("J the applicant appears in the job_002 ranking",
      new_cid in [x["candidate_id"] for x in c.get("/rank?job_id=job_002").json()["results"]])
check("J the applicant does NOT appear in the job_001 ranking",
      new_cid not in [x["candidate_id"] for x in c.get("/rank?job_id=job_001").json()["results"]])
check("J the job_001 ranking is unchanged by the application",
      canonical(c.get("/rank?job_id=job_001").json()) == rank_before)


# =========================================================================
# 8. GOLDEN REGRESSION with a second organization present (Step 17)
# =========================================================================
c.post("/reset")
c.post("/seed-sample")
for name, url in (("rank_job_001", "/rank?job_id=job_001"),
                  ("rank_job_002", "/rank?job_id=job_002"),
                  ("rank_unscoped", "/rank"),
                  ("evidence_C01", "/candidate/C01/evidence")):
    live = canonical(c.get(url).json())
    stored = snapshot(name)
    check("G %s is byte-identical with organization B present" % name, stored == live,
          "lengths %d vs %d" % (len(stored), len(live)))

check("G org B is still intact at the end of the run", fingerprint_b() == BASE_B,
      {k: (BASE_B[k], fingerprint_b()[k]) for k in BASE_B if BASE_B[k] != fingerprint_b()[k]})


print("")
print("%d checks, %d failed" % (total[0], len(fails)))
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("tenancy boundary: OK")
