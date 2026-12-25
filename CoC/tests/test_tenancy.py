"""
Tenancy tests for the data-access foundation.

Two things are proven here:

  * one organization's records are unreachable from another organization, and
    the demo reset/reseed no longer empties the whole database; and
  * none of that changed scoring, ranking, evidence, the protected attribute
    firewall, the stability methodology, or the demo dataset.

Note on candidate ids: candidate_core.id is still a single-column primary key,
so ids are unique across the whole database rather than per organization. The
second organization therefore uses B-prefixed ids. That is a documented
limitation of this phase, not something these tests work around silently.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_tenancy.py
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
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

tmp = pathlib.Path(tempfile.mkdtemp()) / "tenancy.db"
import api  # noqa: E402
import repositories  # noqa: E402
import protected_attributes as merit_firewall  # noqa: E402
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


def snapshot(name):
    """Stored golden response, read with an explicit encoding on purpose."""
    path = SNAP_DIR / (name + ".json")
    if not path.exists():
        return None
    with io.open(str(path), "r", encoding="utf-8") as fh:
        return fh.read()


def canonical(payload):
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


ORG_A = repositories.DEFAULT_ORGANIZATION_ID
ORG_B = "org_tenant_b"
CTX_A = repositories.OrgContext(ORG_A)
CTX_B = repositories.OrgContext(ORG_B)

c.post("/reset")
c.post("/seed-sample")


# --- A. the default organization ------------------------------------------
conn = api.get_conn()
orgs = repositories.organizations.list_organizations(conn)
check("A1 exactly one organization exists after init", len(orgs) == 1, [o["id"] for o in orgs])
check("A2 it is the default organization", orgs[0]["id"] == ORG_A, orgs[0]["id"])
check("A3 default organization is flagged is_demo", bool(orgs[0]["is_demo"]))
check("A4 default organization has a name", bool((orgs[0]["name"] or "").strip()), orgs[0]["name"])

# every seeded row was backfilled/assigned to it
for table in ("candidate_core", "job_openings", "candidate_audit", "candidate_timeline"):
    rows = conn.execute(
        "SELECT COUNT(*) AS c FROM %s WHERE organization_id != ?" % table, (ORG_A,)
    ).fetchone()["c"]
    check("A5 %s has no row outside the default organization" % table, rows == 0, rows)

# migration is idempotent and creates no second default organization
cur = conn.cursor()
digest_before = conn.execute(
    "SELECT COUNT(*), SUM(years_experience), SUM(assessment_score) FROM candidate_core"
).fetchone()
report = repositories.apply_tenancy_schema(cur)
conn.commit()
digest_after = conn.execute(
    "SELECT COUNT(*), SUM(years_experience), SUM(assessment_score) FROM candidate_core"
).fetchone()
check("A6 re-running the migration adds no column", report["columns_added"] == [], report["columns_added"])
check("A7 re-running the migration backfills nothing", report["rows_backfilled"] == {},
      report["rows_backfilled"])
check("A8 re-running the migration keeps one organization",
      len(repositories.organizations.list_organizations(conn)) == 1)
check("A9 re-running the migration changes no merit value",
      tuple(digest_before) == tuple(digest_after), (tuple(digest_before), tuple(digest_after)))
conn.close()


# --- the chokepoint itself -------------------------------------------------
def expect_scope_error(label, fn):
    try:
        fn()
    except repositories.TenantScopeError:
        check(label, True)
        return
    except Exception as e:
        check(label, False, "raised %s instead" % type(e).__name__)
        return
    check(label, False, "returned without requiring an organization")


conn = api.get_conn()
expect_scope_error("CP1 candidate lookup refuses a missing context",
                   lambda: repositories.candidates.get_candidate(conn, None, "C01"))
expect_scope_error("CP2 candidate lookup refuses a bare id string",
                   lambda: repositories.candidates.get_candidate(conn, "org_default", "C01"))
expect_scope_error("CP3 job lookup refuses a missing context",
                   lambda: repositories.jobs.get_job(conn, None, "job_001"))
expect_scope_error("CP4 selection lookup refuses a missing context",
                   lambda: repositories.selections.list_selections(conn, None))
expect_scope_error("CP5 protected attribute read refuses a missing context",
                   lambda: repositories.protected_attributes.get_declaration(conn, None, "C01"))
expect_scope_error("CP6 stability read refuses a missing context",
                   lambda: repositories.stability.latest_run(conn, None, "C01"))
expect_scope_error("CP7 demo clear refuses a missing context",
                   lambda: repositories.demo.clear_organization_data(conn, None))
expect_scope_error("CP8 an empty organization id is rejected",
                   lambda: repositories.OrgContext("   "))
conn.close()

# Static guarantee: no tenant-scoped repository function may omit require_org.
import inspect  # noqa: E402

scoped_modules = [
    repositories.candidates, repositories.jobs, repositories.selections,
    repositories.protected_attributes, repositories.stability,
]
missing_guard = []
for mod in scoped_modules:
    for name, fn in vars(mod).items():
        if name.startswith("_") or not inspect.isfunction(fn):
            continue
        if fn.__module__ != mod.__name__:
            continue
        src = inspect.getsource(fn)
        # Either it calls require_org itself, or it delegates to a sibling that does.
        delegates = any(("%s(" % other) in src for other in vars(mod)
                        if other != name and not other.startswith("_")
                        and inspect.isfunction(vars(mod).get(other))
                        and "require_org" in inspect.getsource(vars(mod)[other]))
        if "require_org" not in src and not delegates:
            missing_guard.append("%s.%s" % (mod.__name__, name))
check("CP9 every tenant-scoped repository function requires an organization",
      missing_guard == [], missing_guard)
check("CP10 scoped modules were actually inspected",
      sum(1 for m in scoped_modules for n, f in vars(m).items()
          if inspect.isfunction(f) and f.__module__ == m.__name__) >= 20)


# --- build a second organization -------------------------------------------
conn = api.get_conn()
repositories.organizations.create_organization(conn, ORG_B, "Tenant B Ltd", is_demo=False)
conn.execute(
    """INSERT INTO job_openings (organization_id, id, job_code, title, description,
                                 required_skills, preferred_skills, min_experience, status)
       VALUES (?, 'job_b01', 'TB-001', 'Tenant B Engineer', 'Tenant B role',
               ?, '[]', 2.0, 'Open')""",
    (ORG_B, json.dumps(["Python", "SQL"])),
)
conn.execute(
    """INSERT INTO candidate_core (organization_id, id, job_id, skills, years_experience,
                                   evidence_snippets, assessment_score, assessment_skill_evidence,
                                   raw_resume_text)
       VALUES (?, 'B01', 'job_b01', ?, 5.0, '[]', 0.9, '{}', 'Tenant B resume text')""",
    (ORG_B, json.dumps(["Python", "SQL"])),
)
conn.execute(
    """INSERT INTO candidate_audit (organization_id, candidate_id, job_id, name, email, phone,
                                     location, college, college_tier, employment_gap_months,
                                     zip_code, identity_revealed)
       VALUES (?, 'B01', 'job_b01', 'Tenant B Person', 'b01@tenantb.test', '', '', 'B College',
               'tier2', 0, 'zip_00000', 0)""",
    (ORG_B,),
)
conn.execute(
    """INSERT INTO candidate_selection (organization_id, job_id, candidate_id, status, selected_by)
       VALUES (?, 'job_b01', 'B01', 'SHORTLISTED', 'tenant-b-recruiter')""",
    (ORG_B,),
)
conn.execute(
    """INSERT INTO candidate_protected_attributes
       (organization_id, candidate_id, community_category, consent_given, verification_status)
       VALUES (?, 'B01', 'General', 1, 'Self-declared')""",
    (ORG_B,),
)
conn.execute(
    """INSERT INTO resume_stability_runs
       (organization_id, candidate_id, job_id, baseline_score, baseline_rank, perturbation_count,
        max_score_delta, max_rank_delta, state_flip_count, verdict, pipeline_identity, model_identity)
       VALUES (?, 'B01', 'job_b01', 0.5, 1, 4, 0.0, 0, 0, 'PASS', 'tenant-b', 'tenant-b')""",
    (ORG_B,),
)
b_run_id = conn.execute(
    "SELECT run_id FROM resume_stability_runs WHERE candidate_id = 'B01'"
).fetchone()["run_id"]
conn.execute(
    """INSERT INTO resume_stability_results
       (run_id, perturbation_type, label, score, score_delta, rank, rank_delta, state_flip_count,
        evidence_diff, skills_added, skills_removed, content_preserved, text_changed)
       VALUES (?, 'whitespace_normalization', 'Tenant B row', 0.5, 0.0, 1, 0, 0, '[]', '[]', '[]', 1, 1)""",
    (b_run_id,),
)
conn.commit()
conn.close()


# --- B. candidate isolation ------------------------------------------------
conn = api.get_conn()
check("B1 org A cannot read org B's candidate",
      repositories.candidates.get_candidate(conn, CTX_A, "B01") is None)
check("B2 org B can read its own candidate",
      repositories.candidates.get_candidate(conn, CTX_B, "B01") is not None)
check("B3 org B cannot read org A's candidate",
      repositories.candidates.get_candidate(conn, CTX_B, "C01") is None)
check("B4 org A's candidate list excludes org B",
      "B01" not in [r["id"] for r in repositories.candidates.list_candidates(conn, CTX_A)])
check("B5 org B's candidate list holds only its own",
      [r["id"] for r in repositories.candidates.list_candidates(conn, CTX_B)] == ["B01"])
check("B6 org A candidate count is the demo 20",
      repositories.candidates.count_candidates(conn, CTX_A) == 20,
      repositories.candidates.count_candidates(conn, CTX_A))
check("B7 org A cannot read org B's identity vault row",
      repositories.candidates.get_candidate_identity(conn, CTX_A, "B01") is None)
check("B8 org A's generated candidate id ignores org B's ids",
      repositories.candidates.next_candidate_index(conn, CTX_A) == 21,
      repositories.candidates.next_candidate_index(conn, CTX_A))
check("B9 org B's generated candidate id is independent",
      repositories.candidates.next_candidate_index(conn, CTX_B) == 1,
      repositories.candidates.next_candidate_index(conn, CTX_B))
check("B10 the API reports org B's candidate as absent",
      c.get("/candidate/B01/evidence").status_code == 404)
check("B11 the API reports org B's protected record as absent",
      c.get("/candidate/B01/protected-attributes").status_code == 404)


# --- C. job isolation ------------------------------------------------------
check("C1 org A cannot read org B's job", repositories.jobs.get_job(conn, CTX_A, "job_b01") is None)
check("C2 org A cannot read org B's job by code",
      repositories.jobs.get_job(conn, CTX_A, "TB-001") is None)
check("C3 org B can read its own job", repositories.jobs.get_job(conn, CTX_B, "job_b01") is not None)
check("C4 org A job ids are only its own",
      repositories.jobs.list_job_ids(conn, CTX_A) == ["job_001", "job_002"],
      repositories.jobs.list_job_ids(conn, CTX_A))
check("C5 org B job ids are only its own",
      repositories.jobs.list_job_ids(conn, CTX_B) == ["job_b01"])
check("C6 org A job count excludes org B", repositories.jobs.count_jobs(conn, CTX_A) == 2)
jobs_payload = c.get("/jobs").json()
job_rows = jobs_payload if isinstance(jobs_payload, list) else jobs_payload.get("jobs", [])
check("C7 the API job list excludes org B",
      "job_b01" not in [j["id"] for j in job_rows], [j["id"] for j in job_rows])
check("C8 the API reports org B's job as absent", c.get("/job/job_b01").status_code == 404)
# An unresolvable job reference falls back to the caller's whole pool. That is
# pre-existing behaviour and is deliberately left alone here; what matters for
# tenancy is that the fallback pool is still only the caller's organization.
c9_ids = [x["candidate_id"] for x in c.get("/rank?job_id=job_b01").json()["results"]]
check("C9 ranking org B's job from org A never returns an org B candidate",
      "B01" not in c9_ids, c9_ids[:5])
check("C9b the fallback pool is org A's own candidates only",
      set(c9_ids) <= {"C%02d" % i for i in range(1, 21)}, sorted(set(c9_ids) - {"C%02d" % i for i in range(1, 21)}))


# --- D. selection isolation ------------------------------------------------
check("D1 org A sees no org B selection",
      "B01" not in [r["candidate_id"] for r in repositories.selections.list_selections(conn, CTX_A)])
check("D2 org B sees its own selection",
      [r["candidate_id"] for r in repositories.selections.list_selections(conn, CTX_B)] == ["B01"])
check("D3 org A cannot read org B's selection directly",
      repositories.selections.get_selection(conn, CTX_A, "job_b01", "B01") is None)
check("D4 org B can read its own selection",
      repositories.selections.get_selection(conn, CTX_B, "job_b01", "B01") is not None)
check("D5 selected ids for org B's job are empty from org A",
      repositories.selections.selected_candidate_ids(conn, CTX_A, "job_b01") == [])


# --- E. protected attribute isolation --------------------------------------
check("E1 org A cannot read org B's declaration",
      repositories.protected_attributes.get_declaration(conn, CTX_A, "B01") is None)
check("E2 org B can read its own declaration",
      repositories.protected_attributes.get_declaration(conn, CTX_B, "B01") is not None)
check("E3 org A's declaration count excludes org B",
      repositories.protected_attributes.count_declarations(conn, CTX_A) == 0,
      repositories.protected_attributes.count_declarations(conn, CTX_A))
check("E4 org B's declaration count is its own",
      repositories.protected_attributes.count_declarations(conn, CTX_B) == 1)


# --- F. stability audit isolation ------------------------------------------
check("F1 org A cannot read org B's latest run",
      repositories.stability.latest_run(conn, CTX_A, "B01") is None)
check("F2 org B can read its own latest run",
      repositories.stability.latest_run(conn, CTX_B, "B01") is not None)
check("F3 org A cannot read org B's per-perturbation rows even with the run id",
      repositories.stability.run_results(conn, CTX_A, b_run_id) == [])
check("F4 org B can read its own per-perturbation rows",
      len(repositories.stability.run_results(conn, CTX_B, b_run_id)) == 1)
check("F5 org A cannot read org B's run history",
      repositories.stability.run_history(conn, CTX_A, "B01") == [])
check("F6 org A run count excludes org B",
      repositories.stability.count_runs(conn, CTX_A) == 0)
check("F7 the API reports org B's stability audit as absent",
      c.get("/candidate/B01/stability-audit").status_code == 404)
conn.close()


# --- G. demo reset isolation (mandatory) -----------------------------------
def org_b_fingerprint():
    conn = api.get_conn()
    counts = {}
    for table in ("candidate_core", "candidate_audit", "job_openings", "candidate_selection",
                  "candidate_protected_attributes", "resume_stability_runs"):
        counts[table] = conn.execute(
            "SELECT COUNT(*) AS c FROM %s WHERE organization_id = ?" % table, (ORG_B,)
        ).fetchone()["c"]
    counts["resume_stability_results"] = conn.execute(
        """SELECT COUNT(*) AS c FROM resume_stability_results r
           JOIN resume_stability_runs runs ON runs.run_id = r.run_id
           WHERE runs.organization_id = ?""", (ORG_B,)
    ).fetchone()["c"]
    counts["resume_text"] = conn.execute(
        "SELECT raw_resume_text FROM candidate_core WHERE id = 'B01'"
    ).fetchone()["raw_resume_text"]
    conn.close()
    return counts


before = org_b_fingerprint()
check("G0 org B fingerprint is non-empty to begin with",
      all(v for v in before.values()), before)

check("G1 /reset succeeds", c.post("/reset").status_code == 200)
after_reset = org_b_fingerprint()
check("G2 /reset left every org B row untouched", after_reset == before,
      {k: (before[k], after_reset[k]) for k in before if before[k] != after_reset[k]})
conn = api.get_conn()
check("G3 /reset did clear org A's candidates",
      repositories.candidates.count_candidates(conn, CTX_A) == 0)
check("G4 /reset did clear org A's jobs", repositories.jobs.count_jobs(conn, CTX_A) == 0)
check("G5 /reset kept the locked evaluation criteria row",
      conn.execute("SELECT COUNT(*) AS c FROM evaluation_criteria").fetchone()["c"] == 1)
conn.close()

check("G6 /seed-sample succeeds", c.post("/seed-sample").status_code == 200)
after_seed = org_b_fingerprint()
check("G7 /seed-sample left every org B row untouched", after_seed == before,
      {k: (before[k], after_seed[k]) for k in before if before[k] != after_seed[k]})

conn = api.get_conn()
try:
    repositories.demo.clear_organization_data(conn, CTX_B)
    check("G9 clearing a non-demo organization is refused", False, "it was allowed")
except repositories.demo.DemoResetRefused:
    check("G9 clearing a non-demo organization is refused", True)
check("G10 the refusal deleted nothing from org B", org_b_fingerprint() == before)
conn.close()


# --- H. existing demo behaviour -------------------------------------------
jobs_payload = c.get("/jobs").json()
jobs = jobs_payload if isinstance(jobs_payload, list) else jobs_payload.get("jobs", [])
check("H1 reset then seed gives the two demo jobs",
      sorted(j["id"] for j in jobs if str(j["id"]).startswith("job_0")) == ["job_001", "job_002"],
      [j["id"] for j in jobs])
rank_a = c.get("/rank?job_id=job_001").json()
check("H2 the demo dataset still has 20 candidates", len(rank_a["results"]) == 20,
      len(rank_a["results"]))
crit = c.get("/criteria").json() if c.get("/criteria").status_code == 200 else {}
if crit:
    check("H3 scoring weights are still 50/30/20",
          (round(crit.get("weight_resume", 0), 2), round(crit.get("weight_assessment", 0), 2),
           round(crit.get("weight_experience", 0), 2)) == (0.5, 0.3, 0.2), crit)
    check("H4 criteria are still locked", bool(crit.get("is_locked", crit.get("locked"))), crit)
conn = api.get_conn()
row = conn.execute(
    "SELECT weight_resume, weight_assessment, weight_experience, is_locked FROM evaluation_criteria WHERE id = 1"
).fetchone()
conn.close()
check("H5 the stored criteria row is unchanged 50/30/20 and locked",
      (row["weight_resume"], row["weight_assessment"], row["weight_experience"], row["is_locked"])
      == (0.50, 0.30, 0.20, 1), tuple(row))


# --- I. ranking regression against the golden snapshots --------------------
for name, url in (("rank_job_001", "/rank?job_id=job_001"),
                  ("rank_job_002", "/rank?job_id=job_002"),
                  ("rank_unscoped", "/rank")):
    stored = snapshot(name)
    if stored is None:
        check("I %s snapshot present" % name, False, "missing; run snapshot_tool.py capture")
        continue
    live = canonical(c.get(url).json())
    check("I %s is byte-identical with a second organization present" % name, stored == live,
          "lengths %d vs %d" % (len(stored), len(live)))


# --- J. evidence regression ------------------------------------------------
stored = snapshot("evidence_C01")
if stored is None:
    check("J evidence snapshot present", False, "missing; run snapshot_tool.py capture")
else:
    live = canonical(c.get("/candidate/C01/evidence").json())
    check("J candidate evidence is byte-identical", stored == live,
          "lengths %d vs %d" % (len(stored), len(live)))


# --- K. protected attribute firewall still holds ---------------------------
conn = api.get_conn()
core = dict(repositories.candidates.get_candidate(conn, CTX_A, "C01"))
conn.close()
check("K1 the candidate row now carries organization_id", "organization_id" in core)
payload = merit_firewall.build_ai_candidate_payload(core, resume_text=core.get("raw_resume_text") or "")
check("K2 the AI payload holds no protected field",
      not (set(payload) & set(merit_firewall.PROTECTED_FIELDS)), sorted(set(payload)))
check("K3 the AI payload holds no organization_id either",
      "organization_id" not in payload, sorted(payload))
try:
    merit_firewall.assert_merit_only(payload)
    check("K4 the merit guard accepts the allowlisted payload", True)
except Exception as e:
    check("K4 the merit guard accepts the allowlisted payload", False, e)

leaked = merit_firewall.PROTECTED_FIELDS & set(json.loads(canonical(c.get("/rank?job_id=job_001").json())).keys())
check("K5 no protected field name appears at the top of a ranking response", not leaked, leaked)
rank_text = canonical(c.get("/rank?job_id=job_001").json())
check("K6 no declared community value appears anywhere in the ranking response",
      "community_category" not in rank_text and "disability_status" not in rank_text)
c.post("/candidate/C01/protected-attributes",
       json={"community_category": "General", "consent_given": True})
after_declaration = canonical(c.get("/rank?job_id=job_001").json())
check("K7 declaring protected attributes does not change the ranking response",
      after_declaration == rank_text)


# --- L. stability audit methodology unchanged ------------------------------
resp = c.post("/candidate/C01/stability-audit")
if resp.status_code == 200 and resp.json().get("available"):
    body = resp.json()
    check("L1 the audit still runs exactly four perturbations",
          len(body.get("results", [])) == 4, len(body.get("results", [])))
    check("L2 the perturbation set is unchanged",
          [r["perturbation_type"] for r in body["results"]]
          == list(__import__("resume_stability").PERTURBATION_TYPES),
          [r["perturbation_type"] for r in body["results"]])
    check("L3 a verdict is produced", body.get("verdict") in ("PASS", "REVIEW"), body.get("verdict"))
    stored_run = c.get("/candidate/C01/stability-audit").json()
    check("L4 the stored run is readable back for this organization",
          stored_run.get("available") is True and stored_run.get("run_id") == body.get("run_id"),
          (stored_run.get("available"), stored_run.get("run_id"), body.get("run_id")))
    conn = api.get_conn()
    check("L5 the new run is owned by the default organization",
          repositories.stability.latest_run(conn, CTX_A, "C01") is not None)
    check("L6 org B cannot see the new run",
          repositories.stability.latest_run(conn, CTX_B, "C01") is None)
    conn.close()
else:
    check("L1 stability audit endpoint reachable", False,
          "%s %s" % (resp.status_code, resp.text[:120]))

# The audit must not have rewritten the candidate it audited.
check("L7 the audit left the ranking unchanged",
      canonical(c.get("/rank?job_id=job_001").json()) == snapshot("rank_job_001"))


print("")
print("%d checks, %d failed" % (total[0], len(fails)))
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("tenancy: OK")
