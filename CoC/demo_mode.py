"""A public demo: visitors pick a role instead of typing a password.

Turned on by GLASSBOX_PUBLIC_DEMO=on, for a deployment holding only invented data.
The servers in DEMO_HOSTS are public demos already, so there it is on unless set to off.
At startup it creates one account per role and loads the sample data if there are
no jobs, so a host that wipes its disk on restart comes back ready to use.

The accounts are ordinary ones: access.py limits each to its role and the audit
trail names it. Their passwords are random and never shown, so the only way in is
POST /auth/demo. That stops working, and open demo sessions end, as soon as the
setting is removed or a real account exists: a demo never shares a workspace with
real people.

On a Postgres server the data survives restarts, so visitors cannot clear it there,
and applications they add are erased after KEEP_DAYS, at the next start.
"""
import os

import access
import actors
import passwords
import repositories

ENV_VAR = "GLASSBOX_PUBLIC_DEMO"
# Render tells each service its own address in RENDER_EXTERNAL_HOSTNAME.
DEMO_HOSTS = {"glassbox-xgpl.onrender.com"}
KEEP_DAYS = 7
EMAILS = {role: role + "@demo.invalid" for role in access.ROLES}


def is_demo_account(user) -> bool:
    return user["email"] in EMAILS.values()


def keeps_data() -> bool:
    """Whether what visitors do outlives a restart, so clearing it would be for good."""
    return (os.getenv("DATABASE_URL") or "").strip().startswith(("postgres://", "postgresql://"))


def configured() -> bool:
    setting = (os.getenv(ENV_VAR) or "").strip().lower()
    if not setting:
        return os.getenv("RENDER_EXTERNAL_HOSTNAME") in DEMO_HOSTS
    return setting in ("on", "true", "1")


def _real_account_exists(conn, ctx) -> bool:
    return any(not is_demo_account(member) for member in repositories.accounts.list_members(conn, ctx))


def enabled(conn, ctx) -> bool:
    return configured() and not _real_account_exists(conn, ctx)


def erase_old_visitors(get_conn, ctx, sample_ids):
    """Erase applications visitors added more than KEEP_DAYS ago. Returns their numbers."""
    if not configured():
        return []
    conn = get_conn()
    try:
        if not enabled(conn, ctx):
            return []
        old = [i for i in repositories.applicants.list_older_than(conn, ctx, KEEP_DAYS) if i not in sample_ids]
        for candidate_id in old:
            repositories.erasure.erase_application(conn, ctx, candidate_id, actors.SYSTEM)
            conn.commit()
        return old
    finally:
        conn.close()


def start(get_conn, ctx, load_sample_data):
    """Prepare the demo. Returns a line for the server log, or None when it is off."""
    if not configured():
        return None
    conn = get_conn()
    try:
        if not enabled(conn, ctx):
            return "[GlassBox demo] The public demo is ignored because a real account exists."
        conn.execute("BEGIN IMMEDIATE")  # two servers may start together: the second waits, then finds them made
        existing = {member["email"] for member in repositories.accounts.list_members(conn, ctx)}
        for role, email in EMAILS.items():
            if email not in existing:
                repositories.accounts.add_member(
                    conn, ctx, email, "Demo " + role, role, passwords.hash_password(passwords.new_token()))
        conn.commit()
        empty = not repositories.jobs.list_job_ids(conn, ctx)
    finally:
        conn.close()
    if empty:
        load_sample_data()
    return "[GlassBox demo] Public demo is on: anyone may sign in as any demo role. Keep real data out."
