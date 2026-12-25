"""Password hashing and session tokens, from the standard library only."""
import base64
import hashlib
import hmac
import secrets

MIN_LENGTH = 12
MAX_LENGTH = 256

# OWASP's scrypt setting for about 32 MB per attempt. Stored with each hash, so
# raising it later does not lock anyone out.
_N, _R, _P = 2 ** 15, 8, 3


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                          maxmem=256 * n * r, dklen=32)


def hash_password(password: str) -> str:
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        raise ValueError("Use between %d and %d characters." % (MIN_LENGTH, MAX_LENGTH))
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, _N, _R, _P)
    return "scrypt$%d$%d$%d$%s$%s" % (
        _N, _R, _P, base64.b64encode(salt).decode(), base64.b64encode(digest).decode())


# Checked when no account matches, so a wrong email takes as long as a wrong password.
_DECOY = hash_password(secrets.token_urlsafe(24))


def verify_password(password: str, stored) -> bool:
    _, n, r, p, salt, digest = (stored or _DECOY).split("$")
    actual = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, base64.b64decode(digest)) and bool(stored)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_id(token: str) -> str:
    """What the database stores. A copy of the database cannot be used to sign in."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
