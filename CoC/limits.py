"""How often one caller may use the API.

Three limits: applying (each application stores a resume), the AI and other slow
endpoints (they cost money or tie up the server), and everything together.
Failed sign-ins have their own, stricter limit in sign_in.py.

A signed-in person is counted by account, anyone else by network address. People
behind one college or office connection share an address, so the limits are set
for a crowd rather than for one person.

Before the first account exists, whoever security.py trusts is not limited: that
is the local demo. Counts live in this process, so a restart clears them and each
extra worker process counts separately.
"""
import ipaddress
import math
import re
import time
from collections import defaultdict, deque
from threading import Lock

from starlette.concurrency import run_in_threadpool
from starlette.requests import HTTPConnection
from starlette.responses import JSONResponse

import access
import security

# name: (requests, seconds)
LIMITS = {
    "all": (300, 60),
    "ai": (40, 10 * 60),
    "apply": (60, 60 * 60),
}
_APPLY = re.compile(r"/candidate/apply")
_AI = re.compile(
    r"/ai/(analyze-jd|analyze-resume|match-candidate|skill-intelligence|learning-analysis|evaluate-system)"
    r"|/candidate/[^/]+/(reanalyze|stability-audit)"
    r"|/verification/[^/]+/analyze"
    r"|/candidates/bulk")

clock = time.monotonic
_calls = defaultdict(deque)  # (limit name, caller) -> times, oldest first
_lock = Lock()
_last_sweep = 0.0


def limits_for(method, path):
    names = ["all"]
    path = path.rstrip("/")
    if method == "POST" and _APPLY.fullmatch(path):
        names.append("apply")
    if method == "POST" and _AI.fullmatch(path):
        names.append("ai")
    return names


def caller(host):
    user = access.current_user.get()
    if user:
        return "user:" + user["email"].lower()
    try:
        address = ipaddress.ip_address(host or "")
    except ValueError:
        return "address:" + (host or "unknown")
    if address.version == 6:
        if address.ipv4_mapped:
            return "address:%s" % address.ipv4_mapped
        # One home or phone is given a whole /64, so count that as one caller.
        return "address:%s" % ipaddress.ip_network((address, 64), strict=False)
    return "address:%s" % address


def reserve(names, who):
    """Count this request. Returns 0, or how many seconds to wait; a refused
    request is not counted, so retrying does not extend the wait."""
    global _last_sweep
    now = clock()
    with _lock:
        if now - _last_sweep > 60:
            _last_sweep = now
            for key in [k for k, times in _calls.items() if now - times[-1] >= LIMITS[k[0]][1]]:
                del _calls[key]
        for name in names:
            most, seconds = LIMITS[name]
            times = _calls.get((name, who), ())
            while times and now - times[0] >= seconds:
                times.popleft()
            if len(times) >= most:
                return max(1, math.ceil(times[0] + seconds - now))
        for name in names:
            _calls[(name, who)].append(now)
    return 0


def reset():
    with _lock:
        _calls.clear()


class LimitMiddleware:
    """Runs before the body is read, so a refused upload costs almost nothing."""

    def __init__(self, app, sign_in_required):
        self.app = app
        self.sign_in_required = sign_in_required

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/health":
            return await self.app(scope, receive, send)
        connection = HTTPConnection(scope)
        if (access.current_user.get() is None and security.preauth_allows(connection, security.OP_UNLIMITED)
                and not await run_in_threadpool(self.sign_in_required)):
            return await self.app(scope, receive, send)
        wait = reserve(limits_for(scope["method"], scope["path"]), caller(security.client_host(connection)))
        if not wait:
            return await self.app(scope, receive, send)
        minutes = math.ceil(wait / 60)
        detail = "Too many requests. Try again in %s." % (
            "a minute" if minutes == 1 else "%d minutes" % minutes)
        await JSONResponse({"detail": detail}, 429, {"Retry-After": str(wait)})(scope, receive, send)
