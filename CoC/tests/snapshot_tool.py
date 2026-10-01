"""Golden snapshot capture/compare for tenancy work (Phase 1A).

Captures deterministic ranking + evidence responses from a freshly seeded
throwaway database so that a tenancy refactor can be proven behaviour
preserving.

Usage:
    python tests/snapshot_tool.py capture   # write tests/snapshots/*.json
    python tests/snapshot_tool.py verify    # compare against stored files

All file IO uses explicit UTF-8 in both directions, so a mismatch reported by
this tool is a real content difference and never a console/codepage artefact.
"""
import io
import json
import os
import sys
import tempfile

# Pre-auth authorization (Phase 3A.1): seeding is a privileged demo operation and
# is restricted to loopback callers by default, which the in-process test
# transport is not. Opt in explicitly -- the snapshot tool needs the demo dataset,
# and the refusal behaviour itself is covered by tests/test_preauth_authorization.py.
os.environ["GLASSBOX_PREAUTH_ACCESS"] = "open"

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SNAP_DIR = os.path.join(HERE, "snapshots")
sys.path.insert(0, ROOT)

import api  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

SNAPSHOTS = {
    "rank_job_001": "/rank?job_id=job_001",
    "rank_job_002": "/rank?job_id=job_002",
    "rank_unscoped": "/rank",
    "evidence_C01": "/candidate/C01/evidence",
}


def _read(path):
    with io.open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _write(path, text):
    with io.open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def collect():
    """Seed a throwaway DB and return {name: canonical json text}."""
    tmp = tempfile.mkdtemp(prefix="glassbox_snap_")
    api.DB_PATH = os.path.join(tmp, "snap.db")
    api.init_db()
    client = TestClient(api.app)
    for path in ("/reset", "/seed-sample"):
        resp = client.post(path)
        if resp.status_code != 200:
            raise SystemExit("snapshot setup failed: POST %s -> HTTP %d %s"
                             % (path, resp.status_code, resp.text[:200]))

    out = {}
    for name, url in SNAPSHOTS.items():
        resp = client.get(url)
        if resp.status_code != 200:
            raise SystemExit("snapshot %s failed: HTTP %s" % (name, resp.status_code))
        out[name] = json.dumps(resp.json(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    return out


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "verify"
    if mode not in ("capture", "verify"):
        raise SystemExit("usage: snapshot_tool.py [capture|verify]")

    if not os.path.isdir(SNAP_DIR):
        os.makedirs(SNAP_DIR)

    current = collect()

    if mode == "capture":
        for name, text in current.items():
            _write(os.path.join(SNAP_DIR, name + ".json"), text)
            print("  wrote  %-16s %6d chars" % (name, len(text)))
        return 0

    failed = 0
    for name, text in current.items():
        path = os.path.join(SNAP_DIR, name + ".json")
        if not os.path.exists(path):
            print("  MISSING  %s (run capture first)" % name)
            failed += 1
            continue
        stored = _read(path)
        if stored == text:
            print("  MATCH    %-16s %6d chars" % (name, len(text)))
            continue
        failed += 1
        print("  CHANGED  %s" % name)
        s_lines, c_lines = stored.splitlines(), text.splitlines()
        shown = 0
        for i in range(max(len(s_lines), len(c_lines))):
            old = s_lines[i] if i < len(s_lines) else "<eof>"
            new = c_lines[i] if i < len(c_lines) else "<eof>"
            if old != new:
                print("    line %d\n      stored: %s\n      now   : %s" % (i + 1, old, new))
                shown += 1
                if shown >= 10:
                    print("    ... further differences suppressed")
                    break
    if failed:
        print("\nSNAPSHOT VERIFY FAILED (%d of %d)" % (failed, len(current)))
        return 1
    print("\nSNAPSHOT VERIFY OK (%d snapshots byte-identical)" % len(current))
    return 0


if __name__ == "__main__":
    sys.exit(main())
