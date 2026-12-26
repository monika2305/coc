"""Tamper-evident audit ledger, scoped to one organization.

Every decision event is appended here in the same transaction as the event
itself. Each entry carries the SHA-256 hash of the one before it, so editing,
removing or reordering an entry breaks every hash that follows.

It also seals the readable timeline: an entry stores a digest of the timeline row
it describes, so verification notices a timeline row that was edited, deleted or
slipped in behind GlassBox's back. Only the digest is stored, not the text, so
the ledger survives a data deletion without retaining what was deleted.

What this does and does not prove
---------------------------------
Someone who can rewrite the whole database could rebuild the whole chain. What
they cannot do is match a head hash that already left the building. The head is
printed in every exported audit report; pass a saved one to ``verify`` as an
anchor and a rebuilt or truncated chain is caught. Without an anchor this proves
internal consistency only, and the API says so.
"""
import hashlib
import json
from datetime import datetime, timezone

import actors

from .base import require_org

GENESIS_HASH = "0" * 64
EVENT_OPENED = "LEDGER_OPENED"
EVENT_CLEARED = "WORKSPACE_CLEARED"
EVENT_TIMELINE = "TIMELINE"
EVENT_ERASED = "APPLICATION_ERASED"

_CREATE = """
    CREATE TABLE IF NOT EXISTS audit_ledger (
        organization_id TEXT NOT NULL,
        seq INTEGER NOT NULL,
        occurred_at TEXT NOT NULL,
        event_type TEXT NOT NULL,
        subject TEXT NOT NULL,
        actor_kind TEXT NOT NULL,
        actor_label TEXT NOT NULL,
        detail TEXT NOT NULL,
        timeline_id INTEGER,
        record_digest TEXT NOT NULL,
        prev_hash TEXT NOT NULL,
        entry_hash TEXT NOT NULL,
        PRIMARY KEY (organization_id, seq),
        FOREIGN KEY (organization_id) REFERENCES organizations(id)
    )
"""

_HASHED = ("organization_id", "seq", "occurred_at", "event_type", "subject", "actor_kind",
           "actor_label", "detail", "timeline_id", "record_digest", "prev_hash")


def _apply_schema(cursor):
    """Create the ledger, make it append-only, and give the timeline an actor."""
    cursor.execute(_CREATE)
    for verb in ("UPDATE", "DELETE"):
        cursor.execute(
            """CREATE TRIGGER IF NOT EXISTS audit_ledger_no_%s
               BEFORE %s ON audit_ledger
               BEGIN SELECT RAISE(ABORT, 'audit_ledger is append-only'); END"""
            % (verb.lower(), verb))
    columns = {r[1] for r in cursor.execute("PRAGMA table_info(candidate_timeline)")}
    if "actor" not in columns:
        # Older rows stay NULL: who acted was never recorded, so nothing is guessed.
        cursor.execute("ALTER TABLE candidate_timeline ADD COLUMN actor TEXT")


def _digest(values) -> str:
    text = json.dumps(values, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _entry_hash(entry) -> str:
    return _digest([entry[k] for k in _HASHED])


def _row_digest(row) -> str:
    return _digest([row[k] for k in ("id", "candidate_id", "job_id", "step_name",
                                     "status", "description", "created_at", "actor")])


def _write(conn, org_id, event_type, subject, actor, detail, timeline_id, record_digest):
    last = conn.execute(
        "SELECT seq, entry_hash FROM audit_ledger WHERE organization_id = ? ORDER BY seq DESC LIMIT 1",
        (org_id,)).fetchone()
    entry = {
        "organization_id": org_id,
        "seq": (last["seq"] if last else 0) + 1,
        "occurred_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "event_type": event_type,
        "subject": subject or "",
        "actor_kind": actor.kind,
        "actor_label": actor.label,
        "detail": json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
        "timeline_id": timeline_id,
        "record_digest": record_digest,
        "prev_hash": last["entry_hash"] if last else GENESIS_HASH,
    }
    entry["entry_hash"] = _entry_hash(entry)
    names = _HASHED + ("entry_hash",)
    conn.execute(
        "INSERT INTO audit_ledger (%s) VALUES (%s)" % (", ".join(names), ", ".join("?" * len(names))),
        tuple(entry[n] for n in names))
    return entry


def append(conn, ctx, event_type, subject="", detail=None, actor=None, timeline_id=None):
    """Append one entry. The caller commits, so event and entry land together."""
    org_id = require_org(ctx)
    if not conn.in_transaction:
        # Take the write lock before reading the head, so two writers cannot
        # both extend the same entry.
        conn.execute("BEGIN IMMEDIATE")
    actor = actor or actors.current()

    if conn.execute("SELECT 1 FROM audit_ledger WHERE organization_id = ? LIMIT 1",
                    (org_id,)).fetchone() is None:
        before = conn.execute(
            """SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS top FROM candidate_timeline
               WHERE organization_id = ? AND (? IS NULL OR id < ?)""",
            (org_id, timeline_id, timeline_id)).fetchone()
        _write(conn, org_id, EVENT_OPENED, "", actors.SYSTEM,
               {"unsealed_events": before["n"], "unsealed_up_to": before["top"]}, None, "")

    record_digest = ""
    if timeline_id is not None:
        row = conn.execute(
            "SELECT * FROM candidate_timeline WHERE organization_id = ? AND id = ?",
            (org_id, timeline_id)).fetchone()
        record_digest = _row_digest(row)
    return _write(conn, org_id, event_type, subject, actor, detail, timeline_id, record_digest)


def list_entries(conn, ctx, limit=50):
    """The most recent entries, newest first."""
    org_id = require_org(ctx)
    return conn.execute(
        "SELECT * FROM audit_ledger WHERE organization_id = ? ORDER BY seq DESC LIMIT ?",
        (org_id, int(limit))).fetchall()


def export_entries(conn, ctx):
    """Every entry exactly as it was hashed, oldest first, so anyone can recheck it."""
    org_id = require_org(ctx)
    return [dict(r) for r in conn.execute(
        "SELECT * FROM audit_ledger WHERE organization_id = ? ORDER BY seq", (org_id,))]


def list_since_clear(conn, ctx, event_type):
    """Entries of one type since the workspace was last cleared, oldest first."""
    org_id = require_org(ctx)
    return conn.execute(
        """SELECT * FROM audit_ledger WHERE organization_id = ? AND event_type = ? AND seq >
           (SELECT COALESCE(MAX(seq), 0) FROM audit_ledger WHERE organization_id = ? AND event_type = ?)
           ORDER BY seq""", (org_id, event_type, org_id, EVENT_CLEARED)).fetchall()


def verify(conn, ctx, anchor_seq=None, anchor_hash=None):
    """Recompute the whole chain and compare the live timeline against it."""
    org_id = require_org(ctx)
    entries = conn.execute(
        "SELECT * FROM audit_ledger WHERE organization_id = ? ORDER BY seq ASC", (org_id,)).fetchall()
    problems = []

    prev, expected = GENESIS_HASH, 1
    for e in entries:
        if e["seq"] != expected:
            problems.append({"seq": e["seq"], "problem": "ENTRY_MISSING",
                             "message": "Expected entry %d but found %d." % (expected, e["seq"])})
        elif e["prev_hash"] != prev:
            problems.append({"seq": e["seq"], "problem": "CHAIN_BROKEN",
                             "message": "Entry %d does not follow the entry before it." % e["seq"]})
        if _entry_hash(e) != e["entry_hash"]:
            problems.append({"seq": e["seq"], "problem": "ENTRY_ALTERED",
                             "message": "Entry %d no longer matches its hash." % e["seq"]})
        prev, expected = e["entry_hash"], e["seq"] + 1

    # Timeline rows sealed since the last sanctioned clear must still be intact.
    cleared_at = max((e["seq"] for e in entries if e["event_type"] == EVENT_CLEARED), default=0)
    # An applicant's own history goes when they erase their application. The erasure
    # is itself an entry, so a deletion without one still shows.
    erased_at = {e["subject"]: e["seq"] for e in entries if e["event_type"] == EVENT_ERASED}
    sealed = {e["timeline_id"]: e for e in entries
              if e["timeline_id"] is not None and e["seq"] > max(cleared_at, erased_at.get(e["subject"], 0))}
    rows = {r["id"]: r for r in conn.execute(
        "SELECT * FROM candidate_timeline WHERE organization_id = ?", (org_id,))}
    for tid, e in sealed.items():
        if tid not in rows:
            problems.append({"seq": e["seq"], "problem": "EVENT_REMOVED",
                             "message": "Timeline event %d (%s) was deleted." % (tid, e["subject"])})
        elif _row_digest(rows[tid]) != e["record_digest"]:
            problems.append({"seq": e["seq"], "problem": "EVENT_ALTERED",
                             "message": "Timeline event %d (%s) was changed after it was recorded."
                                        % (tid, e["subject"])})
    unsealed_top = json.loads(entries[0]["detail"]).get("unsealed_up_to", 0) if entries else None
    unsealed = 0
    for tid, row in rows.items():
        if tid in sealed:
            continue
        if unsealed_top is None or tid <= unsealed_top:
            unsealed += 1
        else:
            problems.append({"seq": None, "problem": "EVENT_UNRECORDED",
                             "message": "Timeline event %d (%s) was added outside GlassBox."
                                        % (tid, row["candidate_id"])})

    anchor = "NOT_SUPPLIED"
    if anchor_seq is not None or anchor_hash:
        match = next((e for e in entries if e["seq"] == anchor_seq), None)
        ok = bool(match and anchor_hash and match["entry_hash"] == anchor_hash.strip().lower())
        anchor = "MATCHED" if ok else "MISMATCHED"
        if not ok:
            problems.append({"seq": anchor_seq, "problem": "ANCHOR_MISMATCH",
                             "message": "The ledger does not contain the saved anchor. "
                                        "It was rebuilt or cut short."})
    return {
        "intact": not problems,
        "entries": len(entries),
        "head": {"seq": entries[-1]["seq"], "hash": entries[-1]["entry_hash"]} if entries else None,
        "sealed_events": len(sealed),
        "unsealed_events": unsealed,
        "anchor": anchor,
        "problems": problems,
    }
