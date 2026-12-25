"""A saved audit log can be checked without trusting the server that wrote it.

The check runs the browser's own code (frontend/src/checkLog.js) in Node.

    python tests/test_saved_log.py
"""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
for name in ("GLASSBOX_PREAUTH_ACCESS", "RENDER_EXTERNAL_HOSTNAME"):
    os.environ.pop(name, None)
os.environ["GLASSBOX_PUBLIC_DEMO"] = "on"

import api  # noqa: E402
import demo_mode  # noqa: E402
import repositories  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

checks = failures = 0


def check(label, ok, detail=""):
    global checks, failures
    checks += 1
    failures += not ok
    print(("%s  %s%s" % ("PASS" if ok else "FAIL", label, "" if ok else "  -> %r" % (detail,)))
          .encode("ascii", "backslashreplace").decode())


node = shutil.which("node")
if not node:
    sys.exit("Node is needed to run the browser's checker")

work = Path(tempfile.mkdtemp())
api.DB_PATH = work / "log.db"
api.init_db()
CTX = repositories.default_org_context()
demo_mode.start(api.get_conn, CTX, api.load_full_demo)
hr, anyone = (TestClient(api.app, client=("203.0.113.%d" % n, 40000 + n)) for n in (5, 6))
hr.post("/auth/demo", json={"role": "recruiter"})
hr.post("/override", json={"candidate_id": "C01", "recruiter_decision": False, "reason": "No \"SQL\" example"})
conn = api.get_conn()  # text that two languages could easily write differently
repositories.ledger.append(conn, CTX, "TIMELINE", "C02", {"step": "R\u00e9vis\u00e9 \u0ba4\u0bae\u0bbf\u0bb4\u0bcd \U0001f600 \"a\\b\"\n\t\x01\x7f\u2028</x>"})
conn.commit()
conn.close()


def in_browser(cases):
    path = work / "cases.json"
    path.write_text(json.dumps(cases), encoding="utf-8")
    script = ("import {readFileSync} from 'node:fs'; import {checkLog} from %s;"
              "console.log(JSON.stringify(JSON.parse(readFileSync(%s,'utf8')).map(([t,h])=>checkLog(t,h))))"
              % (json.dumps((ROOT / "frontend/src/checkLog.js").as_uri()), json.dumps(path.as_posix())))
    run = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=60)
    if run.returncode:
        sys.exit(run.stderr)
    return json.loads(run.stdout)


check("A1 strangers cannot take the log", anyone.get("/audit-ledger/export").status_code in (401, 403))
saved = hr.get("/audit-ledger/export")
log = saved.json()
entries = log["entries"]
head = hr.get("/audit-ledger/verify").json()["head"]
check("A2 it holds the whole log", len(entries) == head["seq"] and entries[-1]["entry_hash"] == head["hash"])


def edited(change):
    other = copy.deepcopy(log)
    change(other["entries"])
    return json.dumps(other)


def reseal(rows):
    """What someone with full control would do: change one and recompute the rest."""
    rows[3]["actor_label"] = "Someone else"
    previous = rows[2]["entry_hash"]
    for row in rows[3:]:
        row["prev_hash"] = previous
        previous = row["entry_hash"] = repositories.ledger._entry_hash(row)


oldest = entries[5]["entry_hash"]
same, anchored, changed, removed, cut, rebuilt, rebuilt_anchored, junk, empty = in_browser([
    [saved.text, ""], [saved.text, " %s " % oldest.upper()],
    [edited(lambda r: r[3].update(actor_label="Someone else")), ""],
    [edited(lambda r: r.pop(3)), ""],
    [edited(lambda r: r.pop()), head["hash"]],
    [edited(reseal), ""], [edited(reseal), oldest],
    ["not a log", ""], ['{"format":"glassbox-audit-log","entries":[]}', ""]])
check("B1 the browser agrees with the server on every seal", same["intact"] and same["count"] == len(entries), same)
check("B2 and finds a saved hash", anchored["intact"] and anchored["anchored"], anchored)
check("B3 a changed entry shows", changed["problems"] == ["Entry 4 was changed after it was sealed."], changed["problems"])
check("B4 so does a removed one", not removed["intact"])
check("B5 and a log cut short, given its last hash", not cut["intact"], cut)
check("B6 a full rebuild passes without a saved hash, as the page warns", rebuilt["intact"])
check("B7 but not with one", not rebuilt_anchored["intact"])
check("B8 other files are turned away", not junk["readable"] and not empty["readable"])

print("\n%d checks, %d failed" % (checks, failures))
sys.exit(1 if failures else 0)
