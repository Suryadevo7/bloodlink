"""Request dependencies: current user, role checks and audit logging."""
from __future__ import annotations

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import get_db
from .models import AuditLog, Role, User
from .security import decode_token

bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer),
                 db: Session = Depends(get_db)) -> User:
    if creds is None:
        raise HTTPException(401, "not authenticated", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = decode_token(creds.credentials)
    except jwt.PyJWTError:
        raise HTTPException(401, "invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(User, payload["sub"])
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(401, "account not active")
    return user


def require(*roles: Role):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(403, "not allowed for your role")
        return user
    return dep


def staff_bank_id(user: User, bank_id: str) -> str:
    """Staff may only act on their own bank; admins on any bank."""
    if user.role == Role.admin:
        return bank_id
    if user.role == Role.staff and user.bank_id == bank_id:
        return bank_id
    raise HTTPException(403, "you can only manage your own blood bank")


def client_ip(request: Request | None) -> str | None:
    if request is None:
        return None
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else None)


def audit(db: Session, actor: User | None, action: str, entity: str | None = None,
          entity_id: str | None = None, detail: dict | None = None, request: Request | None = None) -> None:
    db.add(AuditLog(actor_id=actor.id if actor else None, action=action, entity=entity,
                    entity_id=entity_id, detail=detail, ip=client_ip(request)))
