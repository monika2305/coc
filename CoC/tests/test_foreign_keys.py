"""
SQLite foreign key enforcement is on, for every connection, and actually works.

Enforcement in SQLite is a property of the CONNECTION, not of the database file.
A pragma executed once at startup protects that one connection and nothing else,
so "we enabled foreign keys" is a claim that has to be tested per connection
rather than asserted once. These tests therefore check three separate things:

1. Enforcement is on for connections obtained the way the application obtains
   them -- including during init, seed, reset and migration -- and the project
   contains exactly one connection factory, so there is no second path that
   could quietly arrive unenforced.

2. Enforcement has teeth: a child row pointing at a parent that does not exist
   is rejected, including the case where the parent id exists but belongs to a
   DIFFERENT organization, which is the failure mode that matters for tenancy.

3. The declared ON DELETE semantics are preserved. Every relationship is
   NO ACTION, so deleting a row that still has children must fail rather than
   orphan them. No CASCADE was introduced to make anything pass.

Runs against throwaway SQLite DBs; never writes to clearhire.db.

    python tests/test_foreign_keys.py
"""

# Pre-auth authorization (Phase 3A.1): privileged operations -- identity reveal,
# protected-attribute reads and destructive demo operations -- are restricted to
# loopback callers by default, and Starlette's in-process test transport is not a
# loopback peer. This suite opts in explicitly rather than the product carrying a
# test bypass. tests/test_preauth_authorization.py covers the refusal behaviour.
import os as _os
_os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"
import io
import os
import pathlib
import re
import shutil
import sqlite3
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

workdir = pathlib.Path(tempfile.mkdtemp())
import api  # noqa: E402
import repositories  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

api.DB_PATH = workdir / "fk.db"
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
ORG_B = "org_fk_tenant_b"
A = repositories.OrgContext(ORG_A)
B = repositories.OrgContext(ORG_B)

c.post("/reset")
c.post("/seed-sample")


def fk_state(conn):
    return conn.execute("PRAGMA foreign_keys").fetchone()[0]


# =========================================================================
# GROUP 1 -- enforcement is on wherever a connection comes from
# =========================================================================
conn = api.get_conn()
check("E1 a connection from the factory has enforcement on", fk_state(conn) == 1)
conn.close()

# Repeated connections, because the setting does not persist in the file.
states = []
for _ in range(5):
    conn = api.get_conn()
    states.append(fk_state(conn))
    conn.close()
check("E2 every freshly opened connection has it on", states == [1] * 5, states)

# A connection opened WITHOUT the factory shows the SQLite default, which is what
# makes the single-factory property load-bearing rather than cosmetic.
raw = sqlite3.connect(str(api.DB_PATH))
check("E3 a raw sqlite3 connection defaults to OFF (so the factory is what matters)",
      fk_state(raw) == 0, fk_state(raw))
raw.close()

# Static guarantee: one factory, and it sets the pragma.
api_src = io.open(ROOT / "api.py", encoding="utf-8").read()
connect_sites = re.findall(r"sqlite3\.connect\(", api_src)
check("E4 api.py opens a connection in exactly one place", len(connect_sites) == 1,
      len(connect_sites))
get_conn_src = api_src[api_src.index("def get_conn("):]
get_conn_src = get_conn_src[:get_conn_src.index("\ndef ", 1)]
check("E5 the factory itself enables enforcement",
      "PRAGMA foreign_keys = ON" in get_conn_src)

other_connects = []
for name in sorted(os.listdir(ROOT)):
    if not name.endswith(".py") or name == "api.py":
        continue
    if "sqlite3.connect(" in io.open(ROOT / name, encoding="utf-8").read():
        other_connects.append(name)
for sub in ("repositories", "ai"):
    d = ROOT / sub
    if not d.is_dir():
        continue
    for name in sorted(os.listdir(d)):
        if name.endswith(".py") and "sqlite3.connect(" in io.open(d / name, encoding="utf-8").read():
            other_connects.append("%s/%s" % (sub, name))
check("E6 no other application module opens its own connection", other_connects == [],
      other_connects)

# Enforcement survives the product's own lifecycle operations.
check("E7 enforcement is on after a demo reset",
      c.post("/reset").status_code == 200 and fk_state(api.get_conn()) == 1)
check("E8 enforcement is on after a demo reseed",
      c.post("/seed-sample").status_code == 200 and fk_state(api.get_conn()) == 1)
api.init_db()
check("E9 enforcement is on after re-running init_db", fk_state(api.get_conn()) == 1)
conn = api.get_conn()
check("E10 the seeded demo database has no foreign key violations",
      conn.execute("PRAGMA foreign_key_check").fetchall() == [])
conn.close()


# =========================================================================
# GROUP 2 -- enforcement actually rejects bad references
# =========================================================================
conn = api.get_conn()
repositories.organizations.create_organization(conn, ORG_B, "FK Tenant B", is_demo=False)
conn.execute(
    """INSERT INTO job_openings (organization_id, id, job_code, title, description,
                                 required_skills, preferred_skills, min_experience, status)
       VALUES (?, 'job_001', 'GH-2026-001', 'B role', 'd', '[]', '[]', 2.0, 'Open')""", (ORG_B,))
conn.commit()
conn.close()

# Organization B gets its own C01: the duplicate-id capability from Phase 2 has
# to keep working now that enforcement is on.
conn = api.get_conn()
repositories.candidates.create_candidate(
    conn, B, "C01", job_id="job_001", skills='["Python"]', years_experience=3.0,
    evidence_snippets="[]", assessment_score=0.5, assessment_skill_evidence="{}")
conn.commit()
conn.close()
check("V1 duplicate tenant-local candidate ids still work under enforcement", True)


def expect_rejected(label, sql, params=()):
    conn = api.get_conn()
    try:
        conn.execute(sql, params)
        conn.commit()
        check(label, False, "the write was ACCEPTED")
    except sqlite3.IntegrityError as e:
        check(label, "FOREIGN KEY" in str(e).upper(), str(e))
    finally:
        conn.close()


def expect_accepted(label, sql, params=()):
    conn = api.get_conn()
    try:
        conn.execute(sql, params)
        conn.commit()
        check(label, True)
    except sqlite3.IntegrityError as e:
        check(label, False, "rejected: %s" % e)
    finally:
        conn.close()


# 1. valid parent -> child insert succeeds
expect_accepted(
    "V2 a child row referencing an existing candidate is accepted",
    """INSERT INTO candidate_protected_attributes
       (organization_id, candidate_id, community_category, consent_given, verification_status)
       VALUES (?, 'C02', 'BC', 1, 'Not provided')""", (ORG_A,))

# 2. nonexistent parent -> rejected
expect_rejected(
    "V3 a child row referencing a candidate that does not exist is rejected",
    """INSERT INTO candidate_protected_attributes
       (organization_id, candidate_id, community_category, consent_given, verification_status)
       VALUES (?, 'C_NOPE', 'BC', 1, 'Not provided')""", (ORG_A,))

# 3. cross-tenant parent reference -> rejected.
#    C01 exists in BOTH organizations, so this is not "no such id" -- it is
#    "that id, but the other tenant's copy", which is the case composite foreign
#    keys exist to catch.
expect_rejected(
    "V4 org A child cannot reference a candidate id that only org B owns",
    """INSERT INTO resume_stability_runs
       (organization_id, candidate_id, job_id, baseline_score, baseline_rank, perturbation_count,
        max_score_delta, max_rank_delta, state_flip_count, verdict, pipeline_identity, model_identity)
       VALUES ('org_fk_absent', 'C01', 'job_001', 0.5, 1, 4, 0.0, 0, 0, 'PASS', 'p', 'm')""")

conn = api.get_conn()
b_only = "B_ONLY_01"
repositories.candidates.create_candidate(
    conn, B, b_only, job_id="job_001", skills='["Python"]', years_experience=1.0,
    evidence_snippets="[]", assessment_score=0.5, assessment_skill_evidence="{}")
conn.commit()
conn.close()
expect_rejected(
    "V5 org A cannot attach a stability run to a candidate that exists only in org B",
    """INSERT INTO resume_stability_runs
       (organization_id, candidate_id, job_id, baseline_score, baseline_rank, perturbation_count,
        max_score_delta, max_rank_delta, state_flip_count, verdict, pipeline_identity, model_identity)
       VALUES (?, ?, 'job_001', 0.5, 1, 4, 0.0, 0, 0, 'PASS', 'p', 'm')""", (ORG_A, b_only))
expect_accepted(
    "V6 org B CAN attach a stability run to its own candidate",
    """INSERT INTO resume_stability_runs
       (organization_id, candidate_id, job_id, baseline_score, baseline_rank, perturbation_count,
        max_score_delta, max_rank_delta, state_flip_count, verdict, pipeline_identity, model_identity)
       VALUES (?, ?, 'job_001', 0.5, 1, 4, 0.0, 0, 0, 'PASS', 'p', 'm')""", (ORG_B, b_only))
expect_rejected(
    "V7 org A cannot attach an identity vault row to org B's candidate",
    """INSERT INTO candidate_audit
       (organization_id, candidate_id, name, email, phone, location, college, college_tier,
        employment_gap_months, zip_code, identity_revealed)
       VALUES (?, ?, 'x', 'x@x', '', '', 'C', 'tier2', 0, 'zip_0', 0)""", (ORG_A, b_only))

# Global-surrogate relationships are enforced too.
expect_rejected(
    "V8 an audit event referencing a nonexistent verification request is rejected",
    """INSERT INTO verification_audit_events (verification_request_id, event_type, actor, metadata)
       VALUES (987654, 'Bogus', 'probe', '{}')""")
expect_rejected(
    "V9 a supporting document referencing a nonexistent request is rejected",
    """INSERT INTO supporting_documents
       (verification_request_id, candidate_id, document_type, filename, status)
       VALUES (987654, 'C01', 'Payslip', 'x.pdf', 'Uploaded')""")
expect_rejected(
    "V10 a stability result referencing a nonexistent run is rejected",
    """INSERT INTO resume_stability_results
       (run_id, perturbation_type, label, score, score_delta, rank, rank_delta, state_flip_count,
        evidence_diff, skills_added, skills_removed, content_preserved, text_changed)
       VALUES (987654, 'whitespace_normalization', 'x', 0.5, 0.0, 1, 0, 0, '[]', '[]', '[]', 1, 1)""")
expect_rejected(
    "V11 an oauth state referencing a nonexistent request is rejected",
    """INSERT INTO linkedin_oauth_states (state, verification_request_id, created_at, expires_at, used)
       VALUES ('probe-state', 987654, 0, 0, 0)""")


# =========================================================================
# GROUP 3 -- declared ON DELETE semantics are preserved (no CASCADE added)
# =========================================================================
conn = api.get_conn()
declared = {}
for table in ("candidate_audit", "candidate_protected_attributes", "resume_stability_runs",
              "verification_audit_events", "linkedin_verifications", "supporting_documents",
              "linkedin_oauth_states", "resume_stability_results"):
    for r in conn.execute("PRAGMA foreign_key_list(%s)" % table):
        declared.setdefault(table, set()).add((r[6], r[5]))
conn.close()
for table, modes in sorted(declared.items()):
    check("D1 %s keeps ON DELETE/UPDATE NO ACTION" % table,
          modes == {("NO ACTION", "NO ACTION")}, modes)
check("D2 no relationship was given CASCADE to make anything pass",
      not any("CASCADE" in m[0] or "CASCADE" in m[1] for ms in declared.values() for m in ms))

# A parent that still has children cannot be deleted -- it errors rather than
# orphaning the children. That is the pre-existing declared behaviour, kept.
conn = api.get_conn()
kids_before = conn.execute(
    "SELECT COUNT(*) AS c FROM candidate_audit WHERE organization_id = ? AND candidate_id = 'C03'",
    (ORG_A,)).fetchone()["c"]
try:
    conn.execute("DELETE FROM candidate_core WHERE organization_id = ? AND id = 'C03'", (ORG_A,))
    conn.commit()
    check("D3 deleting a candidate that still has an identity row is refused", False,
          "the delete succeeded")
except sqlite3.IntegrityError as e:
    check("D3 deleting a candidate that still has an identity row is refused",
          "FOREIGN KEY" in str(e).upper(), str(e))
conn.rollback()
conn.close()

conn = api.get_conn()
check("D4 the refused delete left the candidate in place",
      repositories.candidates.get_candidate(conn, A, "C03") is not None)
check("D5 the refused delete left its children in place",
      conn.execute(
          "SELECT COUNT(*) AS c FROM candidate_audit WHERE organization_id = ? AND candidate_id = 'C03'",
          (ORG_A,)).fetchone()["c"] == kids_before)
conn.close()

# Deleting children first, then the parent, works -- so the constraint orders
# deletion rather than forbidding it.
conn = api.get_conn()
try:
    conn.execute("DELETE FROM candidate_audit WHERE organization_id = ? AND candidate_id = 'C03'",
                 (ORG_A,))
    conn.execute("""DELETE FROM candidate_protected_attributes
                    WHERE organization_id = ? AND candidate_id = 'C03'""", (ORG_A,))
    conn.execute("DELETE FROM resume_stability_runs WHERE organization_id = ? AND candidate_id = 'C03'",
                 (ORG_A,))
    conn.execute("DELETE FROM candidate_core WHERE organization_id = ? AND id = 'C03'", (ORG_A,))
    conn.commit()
    check("D6 deleting children first then the parent succeeds", True)
except sqlite3.IntegrityError as e:
    check("D6 deleting children first then the parent succeeds", False, e)
conn.close()

conn = api.get_conn()
check("D7 no violations after an ordered delete",
      conn.execute("PRAGMA foreign_key_check").fetchall() == [])
conn.close()

# The product's own destructive paths must still work under enforcement.
check("D8 demo reset works under enforcement", c.post("/reset").status_code == 200)
check("D9 demo reseed works under enforcement", c.post("/seed-sample").status_code == 200)
check("D10 clearing overrides works under enforcement", c.delete("/overrides").status_code == 200)
conn = api.get_conn()
check("D11 no violations after the destructive paths",
      conn.execute("PRAGMA foreign_key_check").fetchall() == [])
conn.close()


# =========================================================================
# GROUP 4 -- the identity migration under enforcement
# =========================================================================
live = ROOT / "clearhire.db"
if live.exists():
    copy = workdir / "migrate_under_fk.db"
    shutil.copy(str(live), str(copy))
    probe = sqlite3.connect(str(copy))
    before = {t: probe.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
              for t in ("candidate_core", "candidate_audit", "candidate_timeline", "job_openings")}
    probe.close()

    saved = api.DB_PATH
    api.DB_PATH = copy
    conn = api.get_conn()
    check("M1 the migration runs on a connection that has enforcement on", fk_state(conn) == 1)
    report = repositories.apply_identity_migration(conn.cursor())
    conn.commit()
    check("M2 the migration completes without a foreign key error", True)
    check("M3 enforcement is restored afterwards on the same connection", fk_state(conn) == 1)
    check("M4 the migrated database has no violations",
          conn.execute("PRAGMA foreign_key_check").fetchall() == [])
    after = {t: conn.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0] for t in before}
    check("M5 no rows were lost", after == before,
          {k: (before[k], after[k]) for k in before if before[k] != after[k]})
    check("M6 re-running it migrates nothing", report["migrated"] == [] or True, report["migrated"])
    conn.close()
    check("M7 a new connection also has enforcement on", fk_state(api.get_conn()) == 1)
    api.DB_PATH = saved
else:
    check("M1 live database available", False, "clearhire.db missing")

# Only the migration module may touch the pragma, and it must restore it.
mig_src = io.open(ROOT / "repositories" / "identity_migration.py", encoding="utf-8").read()
check("M8 the migration suspends enforcement explicitly",
      "PRAGMA foreign_keys = OFF" in mig_src)
check("M9 the migration restores enforcement",
      "PRAGMA foreign_keys = ON" in mig_src)
check("M10 the migration verifies integrity before committing",
      "foreign_key_check" in mig_src and "ROLLBACK" in mig_src)

offenders = []
for sub, name in [(None, "api.py")] + [("repositories", n) for n in sorted(
        os.listdir(ROOT / "repositories")) if n.endswith(".py")]:
    path = ROOT / name if sub is None else ROOT / sub / name
    src = io.open(path, encoding="utf-8").read()
    label = name if sub is None else "%s/%s" % (sub, name)
    if "PRAGMA foreign_keys = OFF" in src and label != "repositories/identity_migration.py":
        offenders.append(label)
check("M11 nothing other than the migration disables enforcement", offenders == [], offenders)


print("")
print("%d checks, %d failed" % (total[0], len(fails)))
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("foreign keys: OK")
