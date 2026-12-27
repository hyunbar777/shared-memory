import contextvars
import hashlib
import hmac
import json
import logging
from dataclasses import dataclass

from . import db
from .config import settings

log = logging.getLogger("shared-memory.security")


@dataclass
class Auth:
    agent: str
    read_only: bool = False
    allowed_spaces: list | None = None

    def can_read_space(self, space):
        allowed = self.allowed_spaces or []
        return "*" in allowed or space in allowed

    def require_write(self):
        if self.read_only:
            raise PermissionError("read_only_agent")


current_auth: contextvars.ContextVar[Auth | None] = contextvars.ContextVar("current_auth", default=None)


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def require_admin(auth: Auth) -> None:
    if auth.agent != settings.admin_agent or auth.read_only:
        raise PermissionError("admin_required")


async def authenticate(authorization):
    if not authorization or not authorization.startswith("Bearer "):
        return None
    token = authorization[7:].strip()
    if not token:
        return None
    if settings.mcp_auth_token and hmac.compare_digest(token, settings.mcp_auth_token):
        return Auth(settings.admin_agent, False, ["*"])
    digest = token_hash(token)
    row = await db.fetchrow(
        """SELECT id, agent, read_only, allowed_spaces, last_used_at
           FROM api_tokens
           WHERE token_hash=$1
             AND revoked_at IS NULL
             AND (expires_at IS NULL OR expires_at > now())""",
        digest,
    )
    if not row:
        return None
    try:
        await db.execute(
            """UPDATE api_tokens SET last_used_at=now()
               WHERE id=$1 AND (last_used_at IS NULL OR last_used_at < now() - interval '5 minutes')""",
            row["id"],
        )
    except Exception:
        log.debug("token_last_used_update_failed", exc_info=True)
    allowed = row["allowed_spaces"] or []
    if isinstance(allowed, str):
        allowed = json.loads(allowed)
    return Auth(row["agent"], row["read_only"], allowed)


def get_auth() -> Auth:
    auth = current_auth.get()
    if auth is None:
        return Auth("anonymous", True, [])
    return auth
