"""Temporary limits on sensitive operations, until the first account exists.

Once an account exists, access.py decides by role and nothing in this file grants
anything. Before that there is nobody to sign in, so GLASSBOX_PREAUTH_ACCESS sets
who may reveal identities, read declarations, change the formula or wipe data:

    local   (default) only the operator's own machine (the loopback interface)
    open              anyone; only for a shared demo with disposable data
    closed            nobody

The address comes from the accepted connection, never from a header such as
X-Forwarded-For, because the caller controls headers. Behind a reverse proxy on
the same machine every request looks local, so create an account before deploying.
"""
import os
from typing import Optional

from fastapi import HTTPException

import access

# Loopback peers, as ADDRESSES only. IPv4 loopback is a whole /8, so a prefix
# test is used rather than an equality test against 127.0.0.1 alone. The hostname
# "localhost" is deliberately not accepted: an ASGI server reports the peer's
# numeric address, so a name here would mean something resolved it for us.
_LOOPBACK_EXACT = {"::1", "::ffff:127.0.0.1"}
_LOOPBACK_V4_PREFIX = "127."

MODE_LOCAL = "local"
MODE_OPEN = "open"
MODE_CLOSED = "closed"
_VALID_MODES = (MODE_LOCAL, MODE_OPEN, MODE_CLOSED)

ENV_VAR = "GLASSBOX_PREAUTH_ACCESS"

# Operations guarded here.
OP_REVEAL_IDENTITY = "reveal_candidate_identity"
OP_ISSUE_LINK = "issue_application_link"
OP_ACT_FOR_CANDIDATE = "act_for_candidate"
OP_UNLIMITED = "skip_request_limits"
OP_READ_IDENTITY = "read_candidate_identity"
OP_READ_PROTECTED = "read_protected_attributes"
OP_READ_IMPACT = "read_impact_ratios"
OP_RESET_DEMO = "reset_demo_data"
OP_SEED_DEMO = "seed_demo_data"
OP_CLEAR_OVERRIDES = "clear_override_history"
OP_BULK_REPLACE = "bulk_replace_candidates"
OP_UPDATE_CRITERIA = "update_evaluation_criteria"

# The permission each needs once people can sign in. Checked here as well as in
# access.py because replacing a pool is one option of an ordinary upload.
PERMISSION = {
    OP_REVEAL_IDENTITY: access.IDENTITY,
    OP_READ_IDENTITY: access.IDENTITY,
    OP_ISSUE_LINK: access.IDENTITY,
    OP_READ_PROTECTED: access.PROTECTED,
    OP_READ_IMPACT: access.IMPACT,
    OP_RESET_DEMO: access.ADMIN,
    OP_SEED_DEMO: access.ADMIN,
    OP_CLEAR_OVERRIDES: access.ADMIN,
    OP_BULK_REPLACE: access.ADMIN,
    OP_UPDATE_CRITERIA: access.ADMIN,
}


def preauth_mode() -> str:
    """The configured mode, read fresh so tests and operators can change it.

    An unset variable means `local`. An unrecognised value fails closed rather
    than silently falling back to something permissive.
    """
    raw = (os.getenv(ENV_VAR) or "").strip().lower()
    if not raw:
        return MODE_LOCAL
    if raw not in _VALID_MODES:
        return MODE_CLOSED
    return raw


def is_loopback(host: Optional[str]) -> bool:
    if not host:
        return False
    host = host.strip().lower()
    if host in _LOOPBACK_EXACT:
        return True
    return host.startswith(_LOOPBACK_V4_PREFIX)


def client_host(request) -> Optional[str]:
    """The transport peer address, or None when there is no peer.

    Taken from the ASGI scope only. No request header is consulted.
    """
    client = getattr(request, "client", None)
    return getattr(client, "host", None) if client else None


def preauth_allows(request, operation: str) -> bool:
    mode = preauth_mode()
    if mode == MODE_OPEN:
        return True
    if mode == MODE_CLOSED:
        return False
    return is_loopback(client_host(request))


def require_preauth_privilege(request, operation: str) -> None:
    """Raise 403 unless this operation is permitted. Says nothing about the data."""
    if access.current_user.get() is not None:
        return access.require(PERMISSION[operation])
    if preauth_allows(request, operation):
        return
    raise HTTPException(
        status_code=403,
        detail=("This operation (%s) is restricted to the local operator until an account "
                "exists. Create one with manage_users.py, or set %s=open for a demo with "
                "disposable data." % (operation, ENV_VAR)),
    )


def startup_banner() -> Optional[str]:
    """A warning to print when the configuration is deliberately permissive."""
    mode = preauth_mode()
    if mode == MODE_OPEN:
        return ("[GlassBox security] Until an account exists, %s=open: identity reveal, protected attribute "
                "reads and destructive demo operations are callable by ANY client. "
                "Use this only for a demo deployment with disposable data." % ENV_VAR)
    if mode == MODE_LOCAL:
        return ("[GlassBox security] Until an account exists, %s=local (default): sensitive "
                "operations are limited to this machine. Behind a same-host reverse proxy, "
                "create an account first." % ENV_VAR)
    return None
