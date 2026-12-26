"""One caller cannot flood GlassBox, and nobody else pays for it.

    python tests/test_limits.py
"""
import os
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("GLASSBOX_PREAUTH_ACCESS", None)

import api  # noqa: E402
import limits  # noqa: E402
import manage_users  # noqa: E402
import passwords  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


api.DB_PATH = Path(tempfile.mkdtemp()) / "limits.db"
api.init_db()
now = [1000.0]
limits.clock = limits.wall = lambda: now[0]


def reset():
    limits.reset()
    conn = api.get_conn()
    conn.execute("DELETE FROM request_counts")
    conn.commit()
    conn.close()


limits.LIMITS.update({"all": (12, 60), "ai": (3, 600), "apply": (2, 3600)})
OPEN_PAGE = "/protected-attributes/allowed-values"


def client(host="203.0.113.9"):
    return TestClient(api.app, client=(host, 40000))


def codes(c, n, path=OPEN_PAGE):
    return [c.get(path).status_code for _ in range(n)]


def apply(c):
    return c.post("/candidate/apply", data={"name": "A", "email": "a@example.com", "resume_text": "Python"})


print("== A. which limit covers what")
check("A1 applying", limits.limits_for("POST", "/candidate/apply") == ["all", "apply"])
slow = ["/ai/analyze-jd", "/ai/analyze-resume", "/ai/match-candidate", "/ai/skill-intelligence",
        "/ai/learning-analysis", "/ai/evaluate-system", "/candidate/C01/reanalyze",
        "/candidate/C01/stability-audit", "/verification/7/analyze", "/candidates/bulk"]
check("A2 AI and slow work", all(limits.limits_for("POST", p) == ["all", "ai"] for p in slow))
check("A3 giving feedback is not AI work", limits.limits_for("POST", "/ai/feedback") == ["all"])
real = {p for p, ops in api.app.openapi()["paths"].items() if "post" in ops}
check("A4 every AI address is a real one", all(
    any(limits._AI.fullmatch(p.replace("{", "").replace("}", "")) and
        limits._AI.fullmatch(s) and p.split("/")[1] == s.split("/")[1] and p.split("/")[-1] == s.split("/")[-1]
        for p in real) for s in slow))

print("== B. before any account exists")
check("B1 the local demo is not limited", set(codes(client("127.0.0.1"), 30)) == {200})
got = codes(client(), 13)
check("B2 a stranger is", got == [200] * 12 + [429], got)

print("== C. waiting")
reset()
a = client()
codes(a, 12)
refused = a.get(OPEN_PAGE, headers={"Origin": "http://localhost:5173"})
check("C1 it says how long to wait", refused.headers.get("retry-after") == "60"
      and refused.json()["detail"] == "Too many requests. Try again in a minute.", refused.text)
check("C2 and the browser page may read it", "access-control-allow-origin" in refused.headers)
check("C3 health checks still answer", a.get("/health").status_code == 200)
check("C4 someone else is unaffected", client("198.51.100.7").get(OPEN_PAGE).status_code == 200)
check("C5 a forwarding header does not make a new caller",
      a.get(OPEN_PAGE, headers={"X-Forwarded-For": "8.8.8.8"}).status_code == 429)
now[0] += 59
check("C6 refused just before", a.get(OPEN_PAGE).status_code == 429)
now[0] += 1
check("C7 allowed after, though it kept trying", a.get(OPEN_PAGE).status_code == 200)

print("== D. applying")
reset()
got = [apply(a).status_code for _ in range(3)]
check("D1 a flood of applications is stopped", got == [200, 200, 429], got)
check("D2 other pages still open", a.get(OPEN_PAGE).status_code == 200)
conn = api.get_conn()
stored = conn.execute("SELECT COUNT(*) FROM candidate_core").fetchone()[0]
conn.close()
check("D3 the refused one was not stored", stored == 2, stored)

print("== E. addresses")
check("E1 one IPv6 network is one caller", limits.caller("2001:db8::1") == limits.caller("2001:db8::ffff:1"))
check("E2 different networks are not", limits.caller("2001:db8:0:1::1") != limits.caller("2001:db8:0:2::1"))
check("E3 IPv4 written as IPv6 is the same caller", limits.caller("::ffff:203.0.113.9") == limits.caller("203.0.113.9"))

print("== F. once accounts exist")
SECRET = passwords.new_token()
manage_users.getpass.getpass = lambda prompt: SECRET
staff = {}
for who in ("one", "two"):
    manage_users.main(["add", who + "@example.com", who, "--role", "recruiter"])
    reset()
    staff[who] = client()
    staff[who].post("/auth/sign-in", json={"email": who + "@example.com", "password": SECRET})
reset()
got = [staff["one"].post("/ai/match-candidate", json={}).status_code for _ in range(4)]
check("F1 AI work is limited per person", 429 not in got[:3] and got[3] == 429, got)
check("F2 a colleague at the same address is not", staff["two"].post("/ai/match-candidate", json={}).status_code != 429)
elsewhere = client("198.51.100.8")
elsewhere.cookies.update(staff["one"].cookies)
check("F3 changing address does not reset it", elsewhere.post("/ai/match-candidate", json={}).status_code == 429)
check("F4 being local is no longer an exemption", 429 in codes(client("127.0.0.1"), 13))

print("== G. memory")
now[0] += 4000
client("198.51.100.9").get(OPEN_PAGE)
check("G1 old callers are forgotten", len(limits._calls) == 1, len(limits._calls))

print("== H. several copies of the server")


def shared(who, names=("ai",)):
    return limits.reserve_shared(api.get_conn(), names, who)


reset()
got = [shared("address:a") for _ in range(4)]
check("H1 copies count together", got == [0, 0, 0, 600], got)
check("H2 someone else is unaffected", shared("address:b") == 0)
now[0] += 599
check("H3 refused just before", shared("address:a") == 1)
now[0] += 1
check("H4 allowed after, though it kept trying", shared("address:a") == 0)
conn = api.get_conn()
rows = [tuple(r) for r in conn.execute("SELECT caller, used FROM request_counts")]
conn.close()
check("H5 old counts are deleted and no address is stored", len(rows) == 1 and rows[0][1] == 1
      and "address" not in rows[0][0], rows)
reset()
results = []
crowd = [threading.Thread(target=lambda: results.append(shared("address:c"))) for _ in range(12)]
[c.start() for c in crowd]
[c.join() for c in crowd]
check("H6 at the same moment, no extra ones get in", sorted(results)[:4] == [0, 0, 0, 600] and len(results) == 12, results)


def broken():
    raise sqlite3.OperationalError("away")


gate = limits.LimitMiddleware(None, None, broken)
got = [gate._wait(["all", "ai"], "address:d") for _ in range(4)]
check("H7 without the database this process still counts", got[:3] == [0, 0, 0] and got[3] > 0, got)
gate = limits.LimitMiddleware(None, None, api.get_conn)
[gate._wait(["all", "ai"], "address:e") for _ in range(3)]
limits.reset()  # a new copy, remembering nothing
check("H8 a new copy of the server knows the count", gate._wait(["all", "ai"], "address:e") > 0)

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
