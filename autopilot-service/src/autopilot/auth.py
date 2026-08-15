from __future__ import annotations

from dataclasses import dataclass

import jwt
from fastapi import HTTPException, Request, status

from .config import Settings


@dataclass(frozen=True)
class Principal:
    account_id: str
    session_id: str | None = None
    workspace_id: str | None = None


class Authenticator:
    def __init__(self, settings: Settings):
        self.settings = settings

    def authenticate(self, request: Request) -> Principal:
        if self.settings.auth_mode == "development":
            account_id = request.headers.get("x-autopilot-user", "local-user").strip()
            if not account_id:
                raise self._unauthorized("development user header is blank")
            return Principal(account_id=account_id)

        secret = self.settings.jinear_jwt_secret
        if not secret:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Jinear JWT authentication is not configured",
            )
        token = request.cookies.get("JWT")
        if not token:
            raise self._unauthorized("missing Jinear session")
        try:
            claims = jwt.decode(token, secret, algorithms=["HS512"])
        except jwt.PyJWTError as exc:
            raise self._unauthorized("invalid Jinear session") from exc
        account_id = claims.get("sub")
        if not isinstance(account_id, str) or not account_id:
            raise self._unauthorized("Jinear session has no account")
        session_id = claims.get("session_info_id")
        return Principal(account_id=account_id, session_id=session_id if isinstance(session_id, str) else None)

    @staticmethod
    def _unauthorized(detail: str) -> HTTPException:
        return HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=detail)
