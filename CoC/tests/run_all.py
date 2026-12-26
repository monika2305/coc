"""Run every test suite and the ranking snapshots, several at a time.

    python tests/run_all.py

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


def main():
    suites = {path.stem: [str(path)] for path in sorted(HERE.glob("test_*.py"))}
    suites["snapshots"] = [str(HERE / "snapshot_tool.py"), "verify"]
    failed = []
    checks = 0
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        for name, (code, output) in zip(suites, pool.map(run, suites.values())):
            counted = re.findall(r"^(?:PASS|FAIL)\b", output, re.M)
            checks += len(counted)
            print("%s  %s (%d)" % ("FAIL" if code else "ok  ", name, len(counted)), flush=True)
            if code:
                failed.append(name)
                print(output, flush=True)
    print("\n%d suites, %d checks, %d suites failed" % (len(suites), checks, len(failed)))
    if failed:
        print("FAILED: " + ", ".join(failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
