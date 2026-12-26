"""Run every test suite and the ranking snapshots, several at a time.

    python tests/run_all.py                            # SQLite
    python tests/run_all.py postgres://user:pw@host/db   # a Postgres server for testing

Exits with an error if anything fails, and prints the output of what did.
"""
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
TIMEOUT = 300


def run(command):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    try:
        done = subprocess.run([sys.executable, *command], cwd=HERE.parent, env=env, timeout=TIMEOUT,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return done.returncode, done.stdout.decode("utf-8", "replace")
    except subprocess.TimeoutExpired as late:
        return 1, (late.stdout or b"").decode("utf-8", "replace") + "\nStopped after %d seconds" % TIMEOUT


# These inspect SQLite's own files and catalogue (test_postgres.py covers the same
# promises for Postgres), or insist on the SQLite file they chose.
SQLITE_ONLY = {"test_foreign_keys", "test_identity_schema", "test_tenant_identity_migration",
               "test_no_invented_numbers"}


def main():
    suites = {path.stem: [str(path)] for path in sorted(HERE.glob("test_*.py"))}
    suites["snapshots"] = [str(HERE / "snapshot_tool.py"), "verify"]
    if len(sys.argv) > 1:
        os.environ["GLASSBOX_TEST_POSTGRES"] = sys.argv[1]
        suites = {name: command if name == "test_postgres" else [str(HERE / "on_postgres.py"), *command]
                  for name, command in suites.items() if name not in SQLITE_ONLY}
    failed = []
    notes = []
    checks = 0
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for name, (code, output) in zip(suites, pool.map(run, suites.values())):
            counted = re.findall(r"^(?:PASS|FAIL)\b", output, re.M)
            checks += len(counted)
            print("%s  %s (%d)" % ("FAIL" if code else "ok  ", name, len(counted)), flush=True)
            if code:
                failed.append(name)
                print(output, flush=True)
                lines = [line[:220] for line in output.splitlines() if line.strip() and "Loading weights" not in line]
                notes.append("\n".join(["## " + name] + [s for s in lines if s.startswith("FAIL")][:8] + lines[-6:]))
    print("\n%d suites, %d checks, %d suites failed" % (len(suites), checks, len(failed)))
    if notes and os.getenv("GITHUB_ACTIONS"):  # shown on the run's page without opening the log
        for i in range(0, len(notes), 3):
            text = "\n".join(notes[i:i + 3]).replace("%", "%25").replace("\r", "").replace("\n", "%0A")
            print("::error title=Failed tests::" + text)
    if failed:
        print("FAILED: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
