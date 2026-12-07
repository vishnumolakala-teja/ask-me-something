from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import settings

PASSWORDS = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=2)
DUMMY = PASSWORDS.hash("invalid-account-placeholder")
BEARER = HTTPBearer(auto_error=False)


def secret() -> str:
    key = settings().jwt_secret.get_secret_value()
    if len(key.encode()) < 32 or key.startswith("REPLACE_"):
        raise HTTPException(503, "Authentication is not configured")
    return key


def verify_password(stored: str | None, supplied: str) -> bool:
    try:
        return PASSWORDS.verify(stored or DUMMY, supplied) and stored is not None
    except VerificationError:
        return False


def token(user: UUID) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user),
            "iat": now,
            "exp": now + timedelta(hours=8),
            "aud": "rag-api",
            "iss": "rag-platform",
        },
        secret(),
        algorithm="HS256",
    )


def current_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(BEARER)]):
    if not credentials:
        raise HTTPException(401, "Bearer token required", headers={"WWW-Authenticate": "Bearer"})
    try:
        identity = jwt.decode(
            credentials.credentials,
            secret(),
            algorithms=["HS256"],
            audience="rag-api",
            issuer="rag-platform",
            options={"require": ["sub", "iat", "exp", "aud", "iss"]},
        )
        return UUID(identity["sub"])
    except (jwt.InvalidTokenError, ValueError) as exc:
        raise HTTPException(
            401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"}
        ) from exc


Owner = Annotated[UUID, Depends(current_user)]
