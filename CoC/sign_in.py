"""Sign-in: POST /auth/sign-in, POST /auth/sign-out, GET /auth/me.

This establishes WHO is acting. access.py decides what they may do.

The browser holds a random token in a cookie that page scripts cannot read and
other sites cannot send. The database holds only that token's hash.
"""
import sqlite3
import time
from collections import defaultdict
from threading import Lock

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

import access
import actors
import passwords
import repositories

COOKIE = "glassbox_session"
SESSION_HOURS = 12
WINDOW_SECONDS = 15 * 60
MAX_FAILURES_PER_ACCOUNT = 5
MAX_FAILURES_PER_ADDRESS = 25

_failures = defaultdict(list)
_lock = Lock()


class SignInRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=passwords.MAX_LENGTH)


def _reserve_attempt(keys):
    """Count an attempt before checking it, so parallel guesses cannot slip through."""
    now = time.monotonic()
    with _lock:
        for key in [k for k, times in _failures.items() if now - times[-1] > WINDOW_SECONDS]:
            del _failures[key]
        for key, limit in keys.items():
            recent = [t for t in _failures.get(key, []) if now - t <= WINDOW_SECONDS]
            if len(recent) >= limit:
                raise HTTPException(429, "Too many attempts. Wait 15 minutes and try again.",
                                    headers={"Retry-After": str(WINDOW_SECONDS)})
        for key in keys:
            _failures[key].append(now)


def _clear_attempts(keys):
    with _lock:
        for key in keys:
            _failures.pop(key, None)


def _public(user):
    return {"email": user["email"], "name": user["display_name"], "role": user["role"]}


def build_router(get_conn, organization):
    """``get_conn`` and ``organization`` are the application's own, passed in to avoid a cycle."""
    router = APIRouter(prefix="/auth")

    @router.post("/sign-in")
    def sign_in(payload: SignInRequest, request: Request, response: Response):
        email = payload.email.strip()
        address = request.client.host if request.client else ""
        account_key = ("account", address, email.lower())
        _reserve_attempt({account_key: MAX_FAILURES_PER_ACCOUNT,
                          ("address", address): MAX_FAILURES_PER_ADDRESS})
        ctx = organization()
        conn = get_conn()
        try:
            user = repositories.accounts.find_for_sign_in(conn, ctx, email)
            if not passwords.verify_password(payload.password, user and user["password_hash"]):
                raise HTTPException(401, "Email or password is incorrect.")
            old = request.cookies.get(COOKIE)
            if old:
                repositories.accounts.revoke_session(conn, ctx, passwords.token_id(old))
            token = passwords.new_token()
            repositories.accounts.create_session(
                conn, ctx, passwords.token_id(token), user["id"], SESSION_HOURS,
                request.headers.get("user-agent", "")[:200], address)
            repositories.ledger.append(conn, ctx, "SIGNED_IN", actor=actors.from_user(user))
            conn.commit()
        finally:
            conn.close()
        _clear_attempts([account_key])
        response.set_cookie(COOKIE, token, max_age=SESSION_HOURS * 3600, httponly=True,
                            samesite="strict", secure=request.url.scheme == "https", path="/")
        return {"signed_in": True, "user": _public(user)}

    @router.post("/sign-out")
    def sign_out(request: Request, response: Response):
        token = request.cookies.get(COOKIE)
        if token:
            ctx = organization()
            conn = get_conn()
            try:
                if repositories.accounts.revoke_session(conn, ctx, passwords.token_id(token)):
                    repositories.ledger.append(conn, ctx, "SIGNED_OUT")
                conn.commit()
            finally:
                conn.close()
        response.delete_cookie(COOKIE, path="/", httponly=True, samesite="strict")
        return {"signed_in": False}

    @router.get("/me")
    def me(request: Request):
        user = find_user(get_conn, organization, request.cookies.get(COOKIE))
        return {"signed_in": bool(user), "user": _public(user) if user else None,
                "sign_in_required": bool(user) or access.sign_in_required(get_conn, organization),
                "permissions": sorted(access.ROLES[user["role"]]) if user else []}

    return router


def find_user(get_conn, organization, token):
    """The signed-in person for a session token, or None."""
    if not token:
        return None
    conn = get_conn()
    try:
        return repositories.accounts.find_session_user(conn, organization(), passwords.token_id(token))
    except sqlite3.OperationalError as error:
        # Never quietly downgrade someone to "unidentified": fail the request.
        raise HTTPException(503, "Could not check your session. Try again.") from error
    finally:
        conn.close()
