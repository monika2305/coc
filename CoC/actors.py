"""Who did it: actor attribution for every audit event.

GlassBox used to write the literal "HR Recruiter" into its audit trail whoever
acted. That is worse than recording nothing, because it reads like a fact.

GlassBox has no sign-in yet, so the server cannot KNOW who a person is. This
module records exactly what is known and says so in the label itself:

    "Monika M (self-declared)"   a name typed into the console, not verified
    "Unidentified HR user"       an HR action with no name supplied
    "Candidate"                  a step on the candidate's side of the product
    "System"                     something GlassBox did by itself

A self-declared name is an accountability aid, NOT authentication, and grants no
permission anywhere. When sign-in lands, `current()` is the one place to change.
"""
import re
from contextvars import ContextVar
from dataclasses import dataclass
from urllib.parse import unquote

HEADER = "X-GlassBox-Actor"
MAX_NAME_LENGTH = 80

KIND_HR = "hr"
KIND_CANDIDATE = "candidate"
KIND_SYSTEM = "system"


@dataclass(frozen=True)
class Actor:
    kind: str
    label: str
    declared_name: str = ""


SYSTEM = Actor(KIND_SYSTEM, "System")
UNIDENTIFIED_HR = Actor(KIND_HR, "Unidentified HR user")

# No request in progress (startup, background threads) means GlassBox itself.
_current = ContextVar("glassbox_actor", default=SYSTEM)


def clean_name(raw) -> str:
    """A declared name made safe to store: decoded, single-line, bounded.

    Parentheses are dropped so a name cannot imitate this module's own
    "(self-declared)" qualifier or claim to be "(verified)".
    """
    text = unquote(str(raw or ""))
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    text = re.sub(r"[()\[\]{}<>]", " ", text)
    return re.sub(r"\s+", " ", text).strip()[:MAX_NAME_LENGTH].strip()


def from_header(raw) -> Actor:
    name = clean_name(raw)
    if not name:
        return UNIDENTIFIED_HR
    return Actor(KIND_HR, "%s (self-declared)" % name, name)


def current() -> Actor:
    """The actor for the request being handled."""
    return _current.get()


def candidate() -> Actor:
    """The actor for a candidate-side step.

    The console can open the candidate screens itself for demonstration. When it
    does, a consent or upload was not made by the candidate, so it is labelled.
    """
    session = _current.get()
    if session.declared_name:
        return Actor(KIND_CANDIDATE,
                     "Candidate step performed in %s's HR session" % session.declared_name)
    return Actor(KIND_CANDIDATE, "Candidate")


class ActorMiddleware:
    """Resolve the actor once per request.

    Plain ASGI rather than BaseHTTPMiddleware so the context variable is visible
    to handlers, including the synchronous ones that run in a worker thread.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        wanted = HEADER.lower().encode("latin-1")
        raw = next((v for k, v in scope.get("headers", []) if k == wanted), b"")
        token = _current.set(from_header(raw.decode("latin-1")))
        try:
            await self.app(scope, receive, send)
        finally:
            _current.reset(token)
