"""Interim authorization for privileged operations that have no owner yet.

WHY THIS EXISTS (AND WHY IT IS TEMPORARY)
-----------------------------------------
GlassBox has no authentication. Tenant isolation is solid -- every repository
call carries an organization context and the database enforces tenant-scoped
keys -- but isolation answers "which organization's data is this?", never "who
is allowed to ask?". Until Phase 3C/3E introduce users, sessions and roles,
a handful of operations have no legitimate owner the server can identify:

    revealing a candidate's identity
    reading declared community / disability data
    resetting or reseeding an organization's data
    clearing recruiter override history
    bulk-replacing a candidate pool

Those are exactly the operations a stranger must not be able to perform, and
"the UI doesn't show the button" is not a control. This module is the smallest
server-side mechanism that fails closed in the meantime.

It is NOT authentication. It identifies no user, grants no role, and must be
deleted in Phase 3F once Compliance/Admin roles exist. Every call site says so.

HOW IT DECIDES
--------------
One environment variable, GLASSBOX_PREAUTH_ACCESS, with three modes:

    local   (default) privileged operations are allowed only when the request's
                      transport peer is the loopback interface -- the operator's
                      own machine. A local demo therefore works with no
                      configuration, and a remote caller is refused.
    open              explicitly allow privileged operations from anywhere. For a
                      shared demo deployment where the operator has accepted that
                      the data is disposable. Announced loudly at startup.
    closed            refuse them everywhere. The correct posture for a real
                      deployment until RBAC lands.

Why the loopback test is a real control and not obscurity: the peer address comes
from the accepted TCP connection via the ASGI scope, not from anything the client
can set. This module deliberately does NOT consult X-Forwarded-For or any other
request header, because a header is client-controlled and trusting one here would
hand the decision to the attacker.

KNOWN LIMITATION, STATED PLAINLY
--------------------------------
If GlassBox is deployed behind a reverse proxy on the same host, the proxy is the
peer, so every forwarded request looks like loopback and `local` mode is
equivalent to `open`. Such a deployment must set GLASSBOX_PREAUTH_ACCESS=closed
until authentication exists. This limitation is the reason this module is an
interim measure rather than a solution: the only correct fix is an authenticated
user with a role, which is Phase 3C-3F.
"""
import os
from typing import Optional

from fastapi import HTTPException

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

# Operations guarded here. Named so denials, logs and tests can refer to the same
# vocabulary, and so Phase 3F has an explicit checklist of what needs a real role.
OP_REVEAL_IDENTITY = "reveal_candidate_identity"
OP_READ_IDENTITY = "read_candidate_identity"
OP_READ_PROTECTED = "read_protected_attributes"
OP_RESET_DEMO = "reset_demo_data"
OP_SEED_DEMO = "seed_demo_data"
OP_CLEAR_OVERRIDES = "clear_override_history"
OP_BULK_REPLACE = "bulk_replace_candidates"
OP_UPDATE_CRITERIA = "update_evaluation_criteria"

# The role that should own each operation once RBAC exists (Phase 3F).
FUTURE_OWNER = {
    OP_REVEAL_IDENTITY: "Recruiter with an explicit reveal right",
    OP_READ_IDENTITY: "Recruiter with an explicit reveal right",
    OP_READ_PROTECTED: "Compliance",
    OP_RESET_DEMO: "Organization Admin",
    OP_SEED_DEMO: "Organization Admin",
    OP_CLEAR_OVERRIDES: "Organization Admin",
    OP_BULK_REPLACE: "Organization Admin",
    OP_UPDATE_CRITERIA: "Organization Admin",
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
    """Raise 403 unless this privileged operation is permitted here.

    Fails closed: anything that is not positively allowed is refused. The denial
    message names the operation and the future owning role so an operator can
    tell a misconfiguration from a genuine authorization boundary, and says
    nothing about the data being protected.
    """
    if preauth_allows(request, operation):
        return
    owner = FUTURE_OWNER.get(operation, "an authorized role")
    raise HTTPException(
        status_code=403,
        detail=(
            "This operation (%s) is restricted. GlassBox has no authentication yet, "
            "so privileged operations are limited to the local operator; set %s=open "
            "only for a disposable demo deployment. It will require the %s role once "
            "authentication and RBAC are in place."
            % (operation, ENV_VAR, owner)
        ),
    )


def startup_banner() -> Optional[str]:
    """A warning to print when the configuration is deliberately permissive."""
    mode = preauth_mode()
    if mode == MODE_OPEN:
        return ("[GlassBox security] %s=open -- identity reveal, protected attribute "
                "reads and destructive demo operations are callable by ANY client. "
                "Use this only for a demo deployment with disposable data." % ENV_VAR)
    if mode == MODE_LOCAL:
        return ("[GlassBox security] %s=local (default) -- privileged operations are "
                "restricted to loopback callers. Behind a same-host reverse proxy use "
                "'closed' until authentication exists." % ENV_VAR)
    return None
