"""Where Vercel finds the server. Everywhere else, start api:app directly."""
import os

# Neon offers a shared address and a direct one. GlassBox pools connections itself
# and is tested on a direct one.
if os.getenv("DATABASE_URL_UNPOOLED"):
    os.environ["DATABASE_URL"] = os.environ["DATABASE_URL_UNPOOLED"]

from api import app  # noqa: E402,F401
