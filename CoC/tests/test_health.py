"""
Tests for GET /health (System Health indicator backend).

Covers the response shape, preservation of every pre-existing payload key,
healthy/degraded logic, and the contract that the endpoint never returns 500
even when the database or the Gemini config check blows up. Also asserts the
check makes no live Gemini call, so polling cannot burn quota.

Runs against a throwaway SQLite DB; never touches clearhire.db.

    python tests/test_health.py
"""
import os, sys, tempfile, pathlib

tmp = pathlib.Path(tempfile.mkdtemp()) / "health.db"
# tests/ lives one level below the app root, where api.py is.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import api
from fastapi.testclient import TestClient

api.DB_PATH = tmp
api.init_db()
c = TestClient(api.app)

fails = []


def check(label, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + label + (("  -> " + str(detail)) if detail else ""))
    if not cond:
        fails.append(label)


# --- shape -----------------------------------------------------------------
r = c.get("/health")
check("health -> 200", r.status_code == 200, r.status_code)
b = r.json()
check("has status", b.get("status") in ("healthy", "degraded"), b.get("status"))
check("has checks dict", isinstance(b.get("checks"), dict))
check("has timestamp", bool(b.get("timestamp")), b.get("timestamp"))
check("checks.database present", "database" in b["checks"])
check("checks.gemini_api present", "gemini_api" in b["checks"])
for k in ("database", "gemini_api"):
    check("%s has ok bool" % k, isinstance(b["checks"][k].get("ok"), bool))
    check("%s has detail str" % k, isinstance(b["checks"][k].get("detail"), str))

# --- original payload keys preserved (extended, not replaced) ---------------
for k in ["brand", "team", "db_path", "candidate_count", "override_event_count",
          "identities_revealed_count", "assessment_submissions_count", "has_jd",
          "evaluation_criteria_locked", "mode"]:
    check("legacy key preserved: " + k, k in b)
check("brand unchanged", b["brand"] == "Glass Box")
check("mode unchanged", b["mode"] == "offline-deterministic-blind")

# --- DB healthy here -------------------------------------------------------
check("database ok when DB reachable", b["checks"]["database"]["ok"] is True, b["checks"]["database"])

# --- gemini: configured vs not --------------------------------------------
_real = api.is_gemini_configured
api.is_gemini_configured = lambda: True
b2 = c.get("/health").json()
check("gemini ok when configured", b2["checks"]["gemini_api"]["ok"] is True)
check("status healthy when all pass", b2["status"] == "healthy", b2["status"])
check("gemini detail says not live-validated", "not validated" in b2["checks"]["gemini_api"]["detail"])

api.is_gemini_configured = lambda: False
b3 = c.get("/health").json()
check("gemini not ok when unconfigured", b3["checks"]["gemini_api"]["ok"] is False)
check("status degraded when a check fails", b3["status"] == "degraded", b3["status"])
check("still HTTP 200 when degraded", c.get("/health").status_code == 200)

# --- gemini check raising must not 500 ------------------------------------
def _boom():
    raise RuntimeError("gemini helper exploded")


api.is_gemini_configured = _boom
r4 = c.get("/health")
check("gemini exception -> still 200", r4.status_code == 200, r4.status_code)
check("gemini exception -> ok false", r4.json()["checks"]["gemini_api"]["ok"] is False)
check("gemini exception -> degraded", r4.json()["status"] == "degraded")
check("gemini exception leaks no message",
      "exploded" not in r4.json()["checks"]["gemini_api"]["detail"],
      r4.json()["checks"]["gemini_api"]["detail"])
api.is_gemini_configured = _real

# --- DB failure must not 500 ----------------------------------------------
_real_conn = api.get_conn


def _bad_conn():
    raise OSError("disk gone at C:/secret/path/clearhire.db")


api.get_conn = _bad_conn
r5 = c.get("/health")
api.get_conn = _real_conn
check("db failure -> still 200", r5.status_code == 200, r5.status_code)
b5 = r5.json()
check("db failure -> database ok false", b5["checks"]["database"]["ok"] is False, b5["checks"]["database"])
check("db failure -> status degraded", b5["status"] == "degraded", b5["status"])
check("db failure -> no path leaked in detail",
      "secret" not in b5["checks"]["database"]["detail"], b5["checks"]["database"]["detail"])
check("db failure -> counts null not crash", b5["override_event_count"] is None, b5["override_event_count"])
check("db failure -> still returns legacy keys", "brand" in b5 and "mode" in b5)

# --- no live Gemini call (quota safety) ------------------------------------
import ai.llm_service as llm
called = {"n": 0}
if hasattr(llm, "get_model"):
    _gm = llm.get_model
    llm.get_model = lambda *a, **k: called.__setitem__("n", called["n"] + 1)
    c.get("/health")
    llm.get_model = _gm
check("health makes no live Gemini call", called["n"] == 0, called["n"])

TOTAL = 34
print("\n%d checks, %d failed" % (TOTAL, len(fails)))
if fails:
    print("FAILED:", fails)
    sys.exit(1)
print("ALL CHECKS PASSED")
