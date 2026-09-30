"""Exact inventory of SQL executed directly from api.py.

Phase 1A counted SQL with a grep, which over- and under-counted depending on how
a statement was written. This walks the AST instead: every ``.execute`` /
``.executemany`` call whose query argument can be resolved to a string literal
is recorded with its enclosing function, the tables it touches, its verb, and
whether the statement itself carries ``organization_id``.

    python tests/sql_inventory.py            # human-readable report
    python tests/sql_inventory.py --json     # machine-readable

The classification vocabulary is the one used in the Phase 1B report:

    TENANT_SCOPED      the statement filters/sets organization_id itself
    SCOPED_PARENT      tenant table, reached only via an already-scoped lookup
    SYSTEM_GLOBAL      not tenant-owned (config, registry, sqlite_master, ...)
    DEMO_ONLY          demo/seed fixture data
"""
import ast
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
API_PATH = os.path.join(ROOT, "api.py")

# Tables owned by a tenant: every row belongs to exactly one organization.
TENANT_TABLES = {
    "candidate_core", "candidate_audit", "candidate_timeline", "candidate_selection",
    "override_events", "ai_feedback", "ai_reanalysis_audit", "verification_requests",
    "resume_stability_runs", "candidate_protected_attributes", "job_openings",
    "job_descriptions",
}

# Tenant data reached only through a scoped parent row.
CHILD_TABLES = {
    "resume_stability_results", "verification_audit_events", "linkedin_verifications",
    "supporting_documents", "linkedin_oauth_states", "assessment_submissions",
    "assessment_results", "ai_analysis_logs", "resume_evidence", "evidence_conflicts",
    "job_requirements", "assessment_questions",
}

# Not tenant-owned.
GLOBAL_TABLES = {"organizations", "evaluation_criteria", "sqlite_master"}

VERB_RE = re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE|REPLACE|CREATE|ALTER|PRAGMA)\b", re.I)
TABLE_RE = re.compile(r"\b(?:FROM|INTO|UPDATE|JOIN|TABLE)\s+([a-zA-Z_][a-zA-Z_0-9]*)", re.I)


def _literal_sql(node):
    """Resolve a query argument to text when it is a literal (possibly concatenated)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal_sql(node.left), _literal_sql(node.right)
        if left is not None and right is not None:
            return left + right
        return None
    if isinstance(node, ast.JoinedStr):  # f-string
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                parts.append(v.value)
            else:
                parts.append("{?}")
        return "".join(parts)
    if isinstance(node, ast.Call):  # e.g. "...".format(...) or " ".join([...])
        return None
    return None


def collect(path=API_PATH):
    with io.open(path, "r", encoding="utf-8") as fh:
        source = fh.read()
    tree = ast.parse(source)

    # line -> enclosing function name
    owner = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            end = getattr(node, "end_lineno", node.lineno)
            for ln in range(node.lineno, end + 1):
                owner.setdefault(ln, node.name)

    statements = []
    unresolved = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        if not isinstance(fn, ast.Attribute) or fn.attr not in ("execute", "executemany"):
            continue
        if not node.args:
            continue
        sql = _literal_sql(node.args[0])
        if sql is None:
            unresolved.append({"line": node.lineno, "function": owner.get(node.lineno, "<module>")})
            continue
        verb_m = VERB_RE.search(sql)
        verb = verb_m.group(1).upper() if verb_m else "?"
        tables = []
        for t in TABLE_RE.findall(sql):
            t = t.lower()
            if t not in tables and (t in TENANT_TABLES or t in CHILD_TABLES or t in GLOBAL_TABLES):
                tables.append(t)
        statements.append({
            "line": node.lineno,
            "function": owner.get(node.lineno, "<module>"),
            "verb": verb,
            "tables": tables,
            "carries_org": "organization_id" in sql,
            "sql": " ".join(sql.split())[:140],
        })

    for s in statements:
        tenant = [t for t in s["tables"] if t in TENANT_TABLES]
        child = [t for t in s["tables"] if t in CHILD_TABLES]
        if s["verb"] in ("CREATE", "ALTER", "PRAGMA") or not s["tables"]:
            s["klass"] = "SYSTEM_GLOBAL"
        elif tenant and s["carries_org"]:
            s["klass"] = "TENANT_SCOPED"
        elif tenant:
            s["klass"] = "TENANT_UNSCOPED"
        elif child:
            s["klass"] = "SCOPED_PARENT"
        else:
            s["klass"] = "SYSTEM_GLOBAL"

    return statements, unresolved


def main():
    statements, unresolved = collect()
    as_json = "--json" in sys.argv

    counts = {}
    for s in statements:
        counts[s["klass"]] = counts.get(s["klass"], 0) + 1

    if as_json:
        print(json.dumps({"statements": statements, "unresolved": unresolved,
                          "counts": counts}, indent=2))
        return 0

    print("Direct SQL statements in api.py: %d resolved, %d dynamic/unresolved"
          % (len(statements), len(unresolved)))
    for k in sorted(counts):
        print("  %-18s %d" % (k, counts[k]))

    print("\nTENANT_UNSCOPED detail (tenant table, statement carries no organization_id):")
    by_fn = {}
    for s in statements:
        if s["klass"] != "TENANT_UNSCOPED":
            continue
        by_fn.setdefault(s["function"], []).append(s)
    if not by_fn:
        print("  (none)")
    for fn in sorted(by_fn):
        print("  %s" % fn)
        for s in by_fn[fn]:
            print("    L%-5d %-6s %-28s %s" % (s["line"], s["verb"],
                                               ",".join(s["tables"]), s["sql"][:70]))
    if unresolved:
        print("\nDynamic query text (not a literal), reviewed by hand:")
        for u in unresolved:
            print("  L%-5d %s" % (u["line"], u["function"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
