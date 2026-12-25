"""
Tenant identity: the same display IDs may be used independently by two organizations.

GlassBox shows recruiters human-readable identifiers -- candidate ``C01``, job
``job_001``, job code ``GH-2026-001``. Those are organization-local names, but
SQLite used to enforce them as globally unique, so a second organization could
not use them at all, and an upsert whose conflict target omitted the organization
could silently overwrite the other tenant's row.

This suite proves the identity model from both directions:

  * the DATABASE expresses it -- the constraint audit reads SQLite's own metadata
    and fails if a tenant-local business identifier is ever made globally unique
    again, so this cannot regress silently through repository code alone;
  * the BEHAVIOUR honours it -- two organizations run the full set of overlapping
    identifiers (same candidate, same job, same pair) through real repository and
    API paths, including every destructive path, and neither disturbs the other.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_tenant_identity_migration.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import io
import json
import os
import pathlib
import shutil
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

workdir = pathlib.Path(tempfile.mkdtemp())
import api  # noqa: E402
import repositories  # noqa: E402
from repositories import identity_migration  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

api.DB_PATH = workdir / "identity.db"
api.init_db()
c = TestClient(api.app)

fails = []
total = [0]


def check(label, cond, detail=""):
    total[0] += 1
    line = ("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else "")
    print(line.encode("ascii", "backslashreplace").decode("ascii"))
    if not cond:
        fails.append(label)


ORG_A = repositories.DEFAULT_ORGANIZATION_ID
ORG_B = "org_identity_b"
A = repositories.OrgContext(ORG_A)
B = repositories.OrgContext(ORG_B)

c.post("/reset")
c.post("/seed-sample")

conn = api.get_conn()
repositories.organizations.create_organization(conn, ORG_B, "Identity Tenant B", is_demo=False)
conn.commit()
conn.close()


def pk_order(conn, table):
    """Primary key columns in key order."""
    rows = [(r[5], r[1]) for r in conn.execute("PRAGMA table_info(%s)" % table) if r[5]]
    return tuple(n for _p, n in sorted(rows, key=lambda x: x[0]))


def unique_keys(conn, table):
    keys = set()
    for idx in conn.execute("PRAGMA index_list(%s)" % table):
        if not idx[2]:
            continue
        keys.add(tuple(r[2] for r in conn.execute("PRAGMA index_info(%s)" % idx[1])))
    return keys


def fk_map(conn, table):
    grouped = {}
    for r in conn.execute("PRAGMA foreign_key_list(%s)" % table):
        g = grouped.setdefault(r[0], [r[2], [], []])
        g[1].append(r[3])
        g[2].append(r[4])
    return {tuple(v[1]): (v[0], tuple(v[2])) for v in grouped.values()}


# =========================================================================
# GROUP 1 -- the database itself expresses the uniqueness model
# =========================================================================
conn = api.get_conn()

for table, keys in identity_migration.intended_tenant_keys().items():
    present = unique_keys(conn, table)
    for want in keys:
        check("C1 %s enforces UNIQUE%s" % (table, list(want)), want in present,
              sorted(present))

# Composite primary keys must lead with the organization.
for table in ("candidate_core", "candidate_audit", "candidate_protected_attributes",
              "assessment_submissions", "job_openings", "job_descriptions"):
    check("C2 %s primary key is (organization_id, <local id>)" % table,
          pk_order(conn, table)[0] == "organization_id", pk_order(conn, table))

# No tenant-local business identifier may carry a global unique constraint. This
# is the check that fails if someone later reintroduces one.
TENANT_LOCAL_KEYS = {
    "candidate_core": (("id",),),
    "candidate_audit": (("candidate_id",),),
    "candidate_protected_attributes": (("candidate_id",),),
    "assessment_submissions": (("candidate_id",),),
    "job_openings": (("id",), ("job_code",)),
    "job_descriptions": (("id",),),
    "candidate_selection": (("job_id", "candidate_id"),),
    "verification_requests": (("candidate_id", "job_id"),),
    "evidence_conflicts": (("job_id", "candidate_id", "skill", "conflict_type"),),
}
for table, forbidden in TENANT_LOCAL_KEYS.items():
    present = unique_keys(conn, table)
    for bad in forbidden:
        check("C3 %s does NOT make %s globally unique" % (table, list(bad)),
              bad not in present, sorted(present))

# Identifiers that are meant to stay global must still be global.
for table, cols in identity_migration.GLOBAL_IDENTITY.items():
    check("C4 %s keeps its global identity on %s" % (table, list(cols)),
          cols in unique_keys(conn, table) or pk_order(conn, table) == cols,
          (sorted(unique_keys(conn, table)), pk_order(conn, table)))

# Surrogate rowids stay global and auto-incrementing.
for table, col in (("candidate_selection", "id"), ("verification_requests", "id"),
                   ("candidate_timeline", "id"), ("resume_stability_runs", "run_id"),
                   ("override_events", "row_id"), ("evidence_conflicts", "id")):
    check("C5 %s.%s remains a global surrogate key" % (table, col),
          pk_order(conn, table) == (col,), pk_order(conn, table))

# Relationship definitions follow the new parent key.
for table in ("candidate_audit", "candidate_protected_attributes", "resume_stability_runs"):
    fks = fk_map(conn, table)
    local = ("organization_id", "candidate_id")
    check("C6 %s references candidate_core by (organization_id, id)" % table,
          fks.get(local) == ("candidate_core", ("organization_id", "id")), fks)

check("C7 the schema has no foreign key violations",
      conn.execute("PRAGMA foreign_key_check").fetchall() == [])

# Rebuilding a table drops its indexes. An earlier version of this migration
# silently dropped the compliance indexes declared outside the migration module,
# which the Protected Attribute Firewall suite caught. Indexes are now captured
# and replayed per table, and this asserts it stays that way.
live_indexes = {r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL")}
for want in ("idx_protected_community", "idx_protected_disability",
             "idx_stability_runs_candidate", "idx_candidate_core_org",
             "idx_protected_attributes_org", "idx_job_openings_org"):
    check("C9 index %s survives the identity migration" % want, want in live_indexes,
          sorted(live_indexes))
conn.close()

# Dormant tables: keyed by a tenant-local id but unused, so deliberately not
# migrated. This fails the moment one of them gains a query, which is exactly
# when it needs tenant scoping.
sources = {}
for name in ("api.py",):
    sources[name] = io.open(ROOT / name, encoding="utf-8").read()
for name in sorted(os.listdir(ROOT / "repositories")):
    if name.endswith(".py"):
        sources["repositories/" + name] = io.open(ROOT / "repositories" / name, encoding="utf-8").read()

for table in identity_migration.DORMANT_TABLES:
    users = []
    for fname, src in sources.items():
        for line in src.splitlines():
            if table not in line:
                continue
            stripped = line.strip()
            if stripped.startswith("#") or stripped.startswith('"') or stripped.startswith("'"):
                continue
            # DDL, the reset table list and the dormant list itself are expected.
            if any(k in line for k in ("CREATE TABLE", "DORMANT_TABLES", "CHILD_SCOPE_PARENTS",
                                       "ALTER TABLE", '("%s"' % table, "'%s'" % table)):
                continue
            if any(v in line.upper() for v in ("SELECT", "INSERT", "UPDATE", "DELETE")):
                users.append("%s: %s" % (fname, stripped[:70]))
    check("C8 %s is still dormant (no query; would need tenant scoping first)" % table,
          users == [], users)


# =========================================================================
# GROUP 2 -- INVARIANT 1: the same candidate id in two organizations
# =========================================================================
def make_candidate(ctx, cid, job_id, skills, years, name):
    conn = api.get_conn()
    repositories.candidates.create_candidate(
        conn, ctx, cid, job_id=job_id, skills=json.dumps(skills), years_experience=years,
        evidence_snippets="[]", assessment_score=0.5, assessment_skill_evidence="{}",
        raw_resume_text="resume for %s in %s" % (cid, ctx.organization_id))
    repositories.candidates.create_identity(
        conn, ctx, cid, job_id=job_id, name=name, email="%s@test" % cid, phone="", location="",
        college="C", college_tier="tier2", employment_gap_months=0, zip_code="zip_00000")
    conn.commit()
    conn.close()


# Organization B gets its own job_001 and its own C01 -- both names already in use
# by organization A's demo data.
conn = api.get_conn()
conn.execute(
    """INSERT INTO job_openings (organization_id, id, job_code, title, description,
                                 required_skills, preferred_skills, min_experience, status)
       VALUES (?, 'job_001', 'GH-2026-001', 'B Backend Engineer', 'B role', ?, '[]', 2.0, 'Open')""",
    (ORG_B, json.dumps(["Python", "SQL"])))
conn.commit()
conn.close()
check("T2 organization B may reuse job id job_001 AND job code GH-2026-001", True)

make_candidate(B, "C01", "job_001", ["Python"], 2.0, "B's First Candidate")
check("T1 organization B may reuse candidate id C01", True)

conn = api.get_conn()
a_c01 = repositories.candidates.get_candidate(conn, A, "C01")
b_c01 = repositories.candidates.get_candidate(conn, B, "C01")
check("T1 both C01 rows exist", a_c01 is not None and b_c01 is not None)
check("T1 each organization reads its own C01 record",
      a_c01["organization_id"] == ORG_A and b_c01["organization_id"] == ORG_B)
check("T1 the two C01 records hold different data",
      a_c01["raw_resume_text"] != b_c01["raw_resume_text"])
check("T1 organization A's C01 was not overwritten",
      a_c01["years_experience"] != 2.0, a_c01["years_experience"])

a_id = repositories.candidates.get_candidate_identity(conn, A, "C01")
b_id = repositories.candidates.get_candidate_identity(conn, B, "C01")
check("T1 identity vault rows are separate per organization",
      a_id["name"] != b_id["name"] and b_id["name"] == "B's First Candidate",
      (a_id["name"], b_id["name"]))

a_job = repositories.jobs.get_job(conn, A, "job_001")
b_job = repositories.jobs.get_job(conn, B, "job_001")
check("T2 each organization reads its own job_001",
      a_job["title"] != b_job["title"], (a_job["title"], b_job["title"]))
check("T2 job code resolves within the organization",
      repositories.jobs.get_job(conn, B, "GH-2026-001")["title"] == b_job["title"])
check("T2 organization A's job_001 is untouched", a_job["title"] == "Senior Backend Engineer",
      a_job["title"])
check("T2 candidate counts per job stay separate",
      repositories.candidates.count_candidates(conn, A, "job_001") == 20
      and repositories.candidates.count_candidates(conn, B, "job_001") == 1,
      (repositories.candidates.count_candidates(conn, A, "job_001"),
       repositories.candidates.count_candidates(conn, B, "job_001")))
conn.close()

# Organization A's ranking must be completely unaffected by B's identical ids.
rank_a = c.get("/rank?job_id=job_001").json()["results"]
check("T2 organization A's ranking still has exactly its own 20 candidates",
      len(rank_a) == 20, len(rank_a))
check("T2 organization A's ranking contains no organization B data",
      all(r["candidate_id"].startswith("C") for r in rank_a))


# =========================================================================
# GROUP 3 -- INVARIANT 3 & 6: same candidate + job pair, independent selection
# =========================================================================
conn = api.get_conn()
repositories.selections.upsert_decision(conn, A, "job_001", "C01", "SELECTED", "Selected for Review")
conn.commit()
conn.close()

conn = api.get_conn()
sel_a = repositories.selections.get_selection(conn, A, "job_001", "C01")
sel_b = repositories.selections.get_selection(conn, B, "job_001", "C01")
check("T3 organization A recorded its own selection for (job_001, C01)", sel_a is not None)
check("T6 organization B's (job_001, C01) remains unselected", sel_b is None)
conn.close()

# Now the reverse: B records a different decision for the identical pair.
conn = api.get_conn()
repositories.selections.upsert_decision(conn, B, "job_001", "C01", "REJECTED", "Rejected")
conn.commit()
sel_a = repositories.selections.get_selection(conn, A, "job_001", "C01")
sel_b = repositories.selections.get_selection(conn, B, "job_001", "C01")
check("T3 both organizations now hold a decision for the same pair",
      sel_a is not None and sel_b is not None)
check("T6 organization A's decision was NOT overwritten by organization B",
      sel_a["status"] == "SELECTED", sel_a["status"])
check("T6 organization B holds its own, different decision",
      sel_b["status"] == "REJECTED", sel_b["status"])
check("T3 the two decisions are physically distinct rows", sel_a["id"] != sel_b["id"])
conn.close()

# And the reverse direction again, to prove neither order is privileged.
conn = api.get_conn()
repositories.selections.upsert_decision(conn, A, "job_001", "C01", "FINAL_INTERVIEW", "Final Interview")
conn.commit()
check("T6 updating organization A's decision leaves organization B's alone",
      repositories.selections.get_selection(conn, B, "job_001", "C01")["status"] == "REJECTED")
check("T6 organization A's own update took effect",
      repositories.selections.get_selection(conn, A, "job_001", "C01")["status"] == "FINAL_INTERVIEW")
conn.close()


# =========================================================================
# GROUP 4 -- INVARIANT 4: protected declarations for the same candidate id
# =========================================================================
from protected_attributes import CandidateProtectedAttributes  # noqa: E402

def declare(ctx, cid, community, consent=True):
    conn = api.get_conn()
    model = CandidateProtectedAttributes(
        candidate_id=cid, community_category=community, consent_given=consent,
        verification_status="Not provided")
    repositories.protected_attributes.upsert_declaration(conn, ctx, model)
    conn.commit()
    conn.close()


declare(A, "C01", "BC")
declare(B, "C01", "SC")
conn = api.get_conn()
dec_a = repositories.protected_attributes.get_declaration(conn, A, "C01")
dec_b = repositories.protected_attributes.get_declaration(conn, B, "C01")
check("T4 both organizations hold a declaration for C01",
      dec_a is not None and dec_b is not None)
check("T4 organization A's declaration was not overwritten by organization B",
      dec_a["community_category"] == "BC", dec_a["community_category"])
check("T4 organization B holds its own declaration",
      dec_b["community_category"] == "SC", dec_b["community_category"])
check("T4 neither declaration changed organization",
      dec_a["organization_id"] == ORG_A and dec_b["organization_id"] == ORG_B)
check("T4 declaration counts are per organization",
      repositories.protected_attributes.count_declarations(conn, A) == 1
      and repositories.protected_attributes.count_declarations(conn, B) == 1)
conn.close()

# Re-declaring in A must update only A.
declare(A, "C01", "ST")
conn = api.get_conn()
check("T4 re-declaring in organization A updated organization A",
      repositories.protected_attributes.get_declaration(conn, A, "C01")["community_category"] == "ST")
check("T4 re-declaring in organization A left organization B untouched",
      repositories.protected_attributes.get_declaration(conn, B, "C01")["community_category"] == "SC")
conn.close()


# =========================================================================
# GROUP 5 -- child records stay attached to the right organization's root
# =========================================================================
conn = api.get_conn()
repositories.timeline.log_event(conn, A, "C01", "A Step", "Complete", "A's event")
repositories.timeline.log_event(conn, B, "C01", "B Step", "Complete", "B's event")
repositories.candidates.save_assessment_submission(
    conn, A, "C01", answers='["a"]', overall_score=0.9, skill_scores='{}', breakdown='{}')
repositories.candidates.save_assessment_submission(
    conn, B, "C01", answers='["b"]', overall_score=0.1, skill_scores='{}', breakdown='{}')
repositories.overrides.insert_event(
    conn, A, candidate_id="C01", ai_rank=1, ai_recommended=True, recruiter_decision=True,
    proxy_group="g", reason="A reason", revealed_at_decision=False)
repositories.overrides.insert_event(
    conn, B, candidate_id="C01", ai_rank=9, ai_recommended=False, recruiter_decision=True,
    proxy_group="g", reason="B reason", revealed_at_decision=False)
repositories.feedback.insert_feedback(
    conn, A, candidate_id="C01", job_id="job_001", feedback_type="CORRECT", ai_feature="F",
    target="Python", rating=5, comment="A comment", corrected_value="", status="LOGGED",
    bias_flag_reason="")
repositories.feedback.insert_feedback(
    conn, B, candidate_id="C01", job_id="job_001", feedback_type="INCORRECT", ai_feature="F",
    target="Python", rating=1, comment="B comment", corrected_value="", status="LOGGED",
    bias_flag_reason="")
req_a = repositories.verification.create_request(conn, A, "C01", "job_001")
req_b = repositories.verification.create_request(conn, B, "C01", "job_001")
run_a = repositories.stability.insert_run(
    conn, A, candidate_id="C01", job_id="job_001", baseline_score=0.7, baseline_rank=1,
    perturbation_count=4, max_score_delta=0.0, max_rank_delta=0, state_flip_count=0,
    verdict="PASS", pipeline_identity="p", model_identity="m")
run_b = repositories.stability.insert_run(
    conn, B, candidate_id="C01", job_id="job_001", baseline_score=0.2, baseline_rank=1,
    perturbation_count=4, max_score_delta=0.0, max_rank_delta=0, state_flip_count=0,
    verdict="REVIEW", pipeline_identity="p", model_identity="m")
conn.commit()

tl_a = repositories.timeline.list_for_candidate(conn, A, "C01")
tl_b = repositories.timeline.list_for_candidate(conn, B, "C01")
check("T5 timeline rows attach to the right organization's candidate",
      all(r["step_name"] != "B Step" for r in tl_a)
      and [r["step_name"] for r in tl_b] == ["B Step"],
      ([r["step_name"] for r in tl_a][-2:], [r["step_name"] for r in tl_b]))

sub_a = repositories.candidates.get_assessment_submission(conn, A, "C01")
sub_b = repositories.candidates.get_assessment_submission(conn, B, "C01")
check("T5 assessment submissions are separate rows for the same candidate id",
      sub_a["overall_score"] == 0.9 and sub_b["overall_score"] == 0.1,
      (sub_a["overall_score"], sub_b["overall_score"]))
check("T5 submission counts are per organization",
      repositories.candidates.count_assessment_submissions(conn, A) == 1
      and repositories.candidates.count_assessment_submissions(conn, B) == 1)

ov_a = [r for r in repositories.overrides.list_events(conn, A) if r["candidate_id"] == "C01"]
ov_b = [r for r in repositories.overrides.list_events(conn, B) if r["candidate_id"] == "C01"]
check("T5 override events stay with their own organization",
      [r["reason"] for r in ov_a] == ["A reason"] and [r["reason"] for r in ov_b] == ["B reason"],
      ([r["reason"] for r in ov_a], [r["reason"] for r in ov_b]))

fb_a = [r for r in repositories.feedback.list_feedback(conn, A) if r["comment"] == "A comment"]
fb_b = [r for r in repositories.feedback.list_feedback(conn, B) if r["comment"] == "B comment"]
check("T5 AI feedback stays with its own organization", len(fb_a) == 1 and len(fb_b) == 1)
check("T5 organization A cannot see organization B's feedback",
      not any(r["comment"] == "B comment" for r in repositories.feedback.list_feedback(conn, A)))

check("T5 verification requests for the identical pair are distinct rows", req_a != req_b)
check("T5 each organization resolves only its own verification request",
      repositories.verification.get_request(conn, A, req_b) is None
      and repositories.verification.get_request(conn, B, req_a) is None)
check("T5 each organization resolves its own request correctly",
      repositories.verification.get_request(conn, A, req_a) is not None
      and repositories.verification.get_request(conn, B, req_b) is not None)

check("T5 stability runs for the same candidate id are distinct", run_a != run_b)
check("T5 each organization reads its own latest stability run",
      repositories.stability.latest_run(conn, A, "C01")["verdict"] == "PASS"
      and repositories.stability.latest_run(conn, B, "C01")["verdict"] == "REVIEW")
check("T5 stability results are not readable across organizations",
      repositories.stability.run_results(conn, A, run_b) == []
      and repositories.stability.run_results(conn, B, run_a) == [])

conn.execute(
    """INSERT INTO evidence_conflicts (organization_id, job_id, candidate_id, skill, source_a,
                                       source_b, evidence_a, evidence_b, conflict_type, severity,
                                       explanation, status)
       VALUES (?, 'job_001', 'C01', 'Python', 'resume', 'assessment', 'a', 'b', 'MISMATCH',
               'HIGH', 'A conflict', 'OPEN')""", (ORG_A,))
conn.execute(
    """INSERT INTO evidence_conflicts (organization_id, job_id, candidate_id, skill, source_a,
                                       source_b, evidence_a, evidence_b, conflict_type, severity,
                                       explanation, status)
       VALUES (?, 'job_001', 'C01', 'Python', 'resume', 'assessment', 'a', 'b', 'MISMATCH',
               'HIGH', 'B conflict', 'OPEN')""", (ORG_B,))
conn.commit()
check("T5 the identical conflict key is allowed once per organization",
      repositories.conflicts.count_conflicts(conn, A) == 1
      and repositories.conflicts.count_conflicts(conn, B) == 1,
      (repositories.conflicts.count_conflicts(conn, A),
       repositories.conflicts.count_conflicts(conn, B)))
conn.close()


# =========================================================================
# GROUP 6 -- INVARIANT 7: destructive paths stop at the organization boundary
# =========================================================================
def org_b_state():
    conn = api.get_conn()
    s = {
        "candidate": repositories.candidates.get_candidate(conn, B, "C01") is not None,
        "identity": repositories.candidates.get_candidate_identity(conn, B, "C01") is not None,
        "selection": (repositories.selections.get_selection(conn, B, "job_001", "C01") or {})
                     and repositories.selections.get_selection(conn, B, "job_001", "C01")["status"],
        "declaration": repositories.protected_attributes.get_declaration(
            conn, B, "C01")["community_category"],
        "timeline": len(repositories.timeline.list_for_candidate(conn, B, "C01")),
        "overrides": len(repositories.overrides.list_events(conn, B)),
        "submission": repositories.candidates.get_assessment_submission(conn, B, "C01")["overall_score"],
        "runs": repositories.stability.count_runs(conn, B, "C01"),
        "conflicts": repositories.conflicts.count_conflicts(conn, B),
        "job": repositories.jobs.get_job(conn, B, "job_001")["title"],
        "requests": repositories.verification.count_requests(conn, B),
    }
    conn.close()
    return s


BEFORE_B = org_b_state()

conn = api.get_conn()
sel_a_row = repositories.selections.get_selection(conn, A, "job_001", "C01")
repositories.selections.delete_selection(conn, A, sel_a_row["id"])
repositories.overrides.clear_events(conn, A)
repositories.candidates.unreveal_all_identities(conn, A)
repositories.verification.set_status(conn, A, req_a, "Wiped")
repositories.conflicts.record_review(conn, A, conn.execute(
    "SELECT id FROM evidence_conflicts WHERE organization_id = ?", (ORG_A,)).fetchone()["id"],
    "DISMISSED", "A review", "A")
conn.commit()
conn.close()
check("T7 deleting organization A's selection left organization B's intact",
      org_b_state()["selection"] == BEFORE_B["selection"], org_b_state()["selection"])
check("T7 clearing organization A's overrides left organization B's intact",
      org_b_state()["overrides"] == BEFORE_B["overrides"])
check("T7 organization A's destructive run changed nothing of organization B's",
      org_b_state() == BEFORE_B,
      {k: (BEFORE_B[k], org_b_state()[k]) for k in BEFORE_B if BEFORE_B[k] != org_b_state()[k]})

# The demo reset is the broadest destructive path in the product.
check("T7 demo reset succeeds", c.post("/reset").status_code == 200)
check("T7 demo reset left every organization B record intact", org_b_state() == BEFORE_B,
      {k: (BEFORE_B[k], org_b_state()[k]) for k in BEFORE_B if BEFORE_B[k] != org_b_state()[k]})
check("T7 reload demo succeeds", c.post("/seed-sample").status_code == 200)
check("T7 reloading the demo left every organization B record intact", org_b_state() == BEFORE_B,
      {k: (BEFORE_B[k], org_b_state()[k]) for k in BEFORE_B if BEFORE_B[k] != org_b_state()[k]})
check("T7 the reseeded demo still has organization A's own 20 candidates",
      len(c.get("/rank?job_id=job_001").json()["results"]) == 20)


# =========================================================================
# GROUP 7 -- INVARIANT 8: referential behaviour and the FK pragma decision
# =========================================================================
conn = api.get_conn()
# Enforcement became permanent in Phase 2.5, so this no longer has to switch it
# on: the composite relationships and the scoped demo clear are exercised under
# the same setting the application actually runs with.
check("T8 connections arrive with foreign key enforcement already on",
      conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
check("T8 the live schema has no foreign key violations",
      conn.execute("PRAGMA foreign_key_check").fetchall() == [])
try:
    repositories.demo.clear_organization_data(conn, A)
    conn.commit()
    check("T8 the scoped demo reset is still FK-clean after the migration", True)
except sqlite3.IntegrityError as e:
    check("T8 the scoped demo reset is still FK-clean after the migration", False, e)
check("T8 no violations after an FK-enforced clear",
      conn.execute("PRAGMA foreign_key_check").fetchall() == [])
conn.close()
check("T8 organization B survived the FK-enforced clear of organization A",
      org_b_state() == BEFORE_B,
      {k: (BEFORE_B[k], org_b_state()[k]) for k in BEFORE_B if BEFORE_B[k] != org_b_state()[k]})
c.post("/reset")
c.post("/seed-sample")


# =========================================================================
# GROUP 8 -- migration preservation and idempotency on a real database
# =========================================================================
live = ROOT / "clearhire.db"
if live.exists():
    copy = workdir / "live_copy.db"
    shutil.copy(str(live), str(copy))
    probe = sqlite3.connect(str(copy))
    before_counts = {t: probe.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                     for t in ("candidate_core", "candidate_audit", "candidate_timeline",
                               "candidate_selection", "override_events", "ai_feedback",
                               "resume_stability_runs", "resume_stability_results",
                               "job_openings", "verification_requests")}
    before_ids = [r[0] for r in probe.execute("SELECT id FROM candidate_core ORDER BY id")]
    probe.close()

    saved = api.DB_PATH
    api.DB_PATH = copy
    api.init_db()          # first pass
    conn = api.get_conn()
    report = repositories.apply_identity_migration(conn.cursor())
    conn.commit()
    check("M re-running the migration migrates nothing", report["migrated"] == [],
          report["migrated"])
    after_counts = {t: conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                    for t in before_counts}
    after_ids = [r[0] for r in conn.execute("SELECT id FROM candidate_core ORDER BY id")]
    check("M every row survived the migration", after_counts == before_counts,
          {k: (before_counts[k], after_counts[k]) for k in before_counts
           if before_counts[k] != after_counts[k]})
    check("M no candidate id changed", after_ids == before_ids)
    check("M every row has an organization",
          conn.execute("SELECT COUNT(*) FROM candidate_core WHERE organization_id IS NULL "
                       "OR TRIM(organization_id) = ''").fetchone()[0] == 0)
    check("M no duplicate tenant-scoped candidate key",
          conn.execute("SELECT COUNT(*) FROM (SELECT organization_id, id FROM candidate_core "
                       "GROUP BY organization_id, id HAVING COUNT(*) > 1)").fetchone()[0] == 0)
    check("M no orphaned identity rows",
          conn.execute("""SELECT COUNT(*) FROM candidate_audit a
                          WHERE NOT EXISTS (SELECT 1 FROM candidate_core c
                              WHERE c.organization_id = a.organization_id
                                AND c.id = a.candidate_id)""").fetchone()[0] == 0)
    check("M no orphaned stability runs",
          conn.execute("""SELECT COUNT(*) FROM resume_stability_runs r
                          WHERE NOT EXISTS (SELECT 1 FROM candidate_core c
                              WHERE c.organization_id = r.organization_id
                                AND c.id = r.candidate_id)""").fetchone()[0] == 0)
    check("M the migrated database reports no FK violations",
          conn.execute("PRAGMA foreign_key_check").fetchall() == [])
    conn.close()
    api.DB_PATH = saved
else:
    check("M live database available for migration test", False, "clearhire.db missing")


print("")
print("%d checks, %d failed" % (total[0], len(fails)))
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("tenant identity: OK")
