from dataclasses import dataclass, field

from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import User
from app.permissions import permissions_for
from app.security import decode_token

bearer = HTTPBearer(auto_error=False)


@dataclass
class Ctx:
    """Request context: authenticated user + tenant. Every business query is scoped by tenant_id."""
    db: Session
    user: User
    perms: set[str] = field(default_factory=set)

    @property
    def tenant_id(self) -> int:
        return self.user.tenant_id

    def can(self, perm: str) -> bool:
        return perm in self.perms


def get_ctx(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer), db: Session = Depends(get_db)
) -> Ctx:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "未登录")
    try:
        payload = decode_token(cred.credentials)
        user_id, tenant_id = int(payload["sub"]), int(payload["tid"])
    except Exception:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "登录已失效，请重新登录")
    user = db.get(User, user_id)
    if user is None or not user.is_active or user.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户不可用")
    return Ctx(db=db, user=user, perms=permissions_for(user.role))


def require(*perms: str):
    def dep(ctx: Ctx = Depends(get_ctx)) -> Ctx:
        missing = [p for p in perms if not ctx.can(p)]
        if missing:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"无权限：{', '.join(missing)}")
        return ctx
    return dep


def idempotency_key(idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> str | None:
    if idempotency_key is not None and not (8 <= len(idempotency_key) <= 80):
        raise HTTPException(400, "Idempotency-Key 长度应为 8-80")
    return idempotency_key
