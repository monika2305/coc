"""Sign-in identifies people, and cannot be guessed, stolen or outlived.

    python tests/test_sign_in.py
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.pop("GLASSBOX_PREAUTH_ACCESS", None)
os.environ["ALLOWED_ORIGINS"] = "http://localhost:5173"

import api  # noqa: E402
import manage_users  # noqa: E402
import passwords  # noqa: E402
import repositories  # noqa: E402
import sign_in  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


api.DB_PATH = Path(tempfile.mkdtemp()) / "sign_in.db"
api.init_db()
CTX = repositories.default_org_context()
SECRET = passwords.new_token()  # generated per run; nothing reusable is written here
EMAIL = "Asha@example.com"


def client(port=40001, host="127.0.0.1"):
    return TestClient(api.app, client=(host, port))


def sql(query, params=(), write=False):
    conn = api.get_conn()
    try:
        rows = conn.execute(query, params).fetchall()
        if write:
            conn.commit()
        return rows
    finally:
        conn.close()


def enter(c, email=EMAIL, password=None):
    return c.post("/auth/sign-in", json={"email": email, "password": password or SECRET})


print("== A. accounts")
manage_users.getpass.getpass = lambda prompt: SECRET
manage_users.main(["add", EMAIL, "Asha (admin)", "--role", "recruiter"])
row = sql("SELECT * FROM users")[0]
check("A1 the password itself is not stored", SECRET not in str(tuple(row)) and row["password_hash"].startswith("scrypt$"))
check("A2 a name cannot carry its own qualifier", row["display_name"] == "Asha admin", row["display_name"])
check("A3 equal passwords hash differently", passwords.hash_password(SECRET) != passwords.hash_password(SECRET))
try:
    passwords.hash_password("short")
    check("A4 short passwords are refused", False)
except ValueError:
    check("A4 short passwords are refused", True)
try:
    manage_users.main(["add", EMAIL.lower(), "Copy"])
    check("A5 one account per email, whatever its case", False)
except SystemExit:
    check("A5 one account per email, whatever its case", len(sql("SELECT * FROM users")) == 1)

print("== B. signing in")
c = client()
check("B1 signed out by default", c.get("/auth/me").json() == {"signed_in": False, "user": None})
wrong, unknown = enter(c, password="not the password"), enter(c, email="nobody@example.com")
check("B2 wrong password and unknown email look the same",
      wrong.status_code == unknown.status_code == 401 and wrong.json() == unknown.json(), (wrong.text, unknown.text))
check("B3 a failure sets no cookie", "set-cookie" not in wrong.headers)
r = enter(c, email=EMAIL.lower())
cookie = r.headers.get("set-cookie", "").lower()
check("B4 the right password works, any email case", r.status_code == 200, r.text)
check("B5 scripts cannot read the cookie, other sites cannot send it",
      "httponly" in cookie and "samesite=strict" in cookie, cookie)
check("B6 the server knows who is there", c.get("/auth/me").json()["user"]["email"] == EMAIL)
check("B7 no hash or token is returned", "scrypt" not in r.text and c.cookies[sign_in.COOKIE] not in r.text)
stored = sql("SELECT id FROM sessions")[0]["id"]
check("B8 the database holds only the token's hash", stored != c.cookies[sign_in.COOKIE])
thief = client()
thief.cookies.set(sign_in.COOKIE, stored)
check("B9 a stolen database row cannot be used as a cookie", not thief.get("/auth/me").json()["signed_in"])
secure = TestClient(api.app, base_url="https://testserver", client=("127.0.0.1", 40003))
check("B10 over https the cookie is https-only", "secure" in enter(secure).headers["set-cookie"].lower())
check("B11 the browser may send it from the console",
      c.get("/auth/me", headers={"Origin": "http://localhost:5173"}).headers.get("access-control-allow-credentials") == "true")
check("B12 but not from another site",
      "access-control-allow-origin" not in c.get("/auth/me", headers={"Origin": "http://evil.example"}).headers)

print("== C. the audit trail")
c.post("/seed-sample")
c.post("/candidate/C03/reveal", headers={"X-GlassBox-Actor": "Somebody Else"})
actor = c.get("/candidate/C03/timeline").json()["timeline"][-1]["actor"]
check("C1 actions carry the signed-in person, not a typed name", actor == "Asha admin (%s)" % EMAIL, actor)
anonymous = client()
anonymous.post("/candidate/C04/reveal", headers={"X-GlassBox-Actor": "Asha admin %28" + EMAIL + "%29"})
actor = c.get("/candidate/C04/timeline").json()["timeline"][-1]["actor"]
check("C2 typing someone's name cannot pass as them", actor.endswith("(self-declared)"), actor)
events = [e["event_type"] for e in c.get("/audit-ledger?limit=500").json()["entries"]]
check("C3 account creation and sign-in are in the ledger", {"ACCOUNT_CREATED", "SIGNED_IN"} <= set(events), events[-5:])
check("C4 the ledger is intact", c.get("/audit-ledger/verify").json()["intact"])
check("C5 a demo reset does not remove accounts",
      c.post("/reset").status_code == 200 and c.get("/auth/me").json()["signed_in"])
check("C6 signing in does not lift the local-only rule",
      (lambda far: (enter(far).status_code, far.get("/candidate/C03/identity").status_code))
      (client(host="203.0.113.9")) == (200, 403))

print("== D. ending a session")
token = c.cookies[sign_in.COOKIE]
c.post("/auth/sign-out")
check("D1 signing out clears the browser", not c.get("/auth/me").json()["signed_in"])
c.cookies.set(sign_in.COOKIE, token)
check("D2 and the old cookie is dead", not c.get("/auth/me").json()["signed_in"])
c = client()
enter(c)
sql("UPDATE sessions SET expires_at = datetime('now', '-1 second')", write=True)
check("D3 sessions expire", not c.get("/auth/me").json()["signed_in"])
c = client()
enter(c)
manage_users.main(["suspend", EMAIL])
check("D4 suspending someone ends their session", not c.get("/auth/me").json()["signed_in"])
check("D5 and they cannot sign in", enter(client()).status_code == 401)
manage_users.main(["restore", EMAIL])
c = client()
check("D6 until restored", enter(c).status_code == 200)
old, SECRET = SECRET, passwords.new_token()
manage_users.main(["password", EMAIL])
check("D7 a new password ends existing sessions", not c.get("/auth/me").json()["signed_in"])
check("D8 and retires the old one", enter(client(), password=old).status_code == 401 and enter(client()).status_code == 200)
first = client()
enter(first)
before = first.cookies[sign_in.COOKIE]
enter(first)
reuse = client()
reuse.cookies.set(sign_in.COOKIE, before)
check("D9 signing in again replaces the session", not reuse.get("/auth/me").json()["signed_in"])

print("== E. guessing")
sign_in._failures.clear()
codes = [enter(client(), password="guess %d" % i).status_code for i in range(6)]
check("E1 the sixth wrong guess is refused", codes == [401] * 5 + [429], codes)
check("E2 even with the right password", enter(client()).status_code == 429)
check("E3 someone elsewhere is not locked out", enter(client(host="198.51.100.7")).status_code == 200)
sign_in._failures.clear()
codes = [enter(client(), email="u%d@example.com" % i).status_code for i in range(sign_in.MAX_FAILURES_PER_ADDRESS + 1)]
check("E4 trying many accounts from one place is refused too", codes[-1] == 429 and codes[0] == 401, codes[-2:])

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
