from fastapi import Depends, Header, HTTPException, Query
from sqlalchemy.orm import Session

from .db import get_db
from .models import Project, ProjectMember, User
from .security import decode_token


def _extract_token(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail={"code": "ERR_AUTH_REQUIRED", "message": "未登录"})
    return authorization.split(" ", 1)[1].strip()


def get_current_user(
    authorization: str | None = Header(default=None), db: Session = Depends(get_db)
) -> User:
    token = _extract_token(authorization)
    user_id = decode_token(token, "access")
    if not user_id:
        raise HTTPException(status_code=401, detail={"code": "ERR_AUTH_REQUIRED", "message": "登录已过期"})
    user = db.get(User, user_id)
    if not user or not user.status:
        raise HTTPException(status_code=401, detail={"code": "ERR_AUTH_REQUIRED", "message": "用户不可用"})
    return user


def user_from_token(token: str, db: Session) -> User | None:
    user_id = decode_token(token, "access")
    if not user_id:
        return None
    return db.get(User, user_id)


def get_project_or_404(db: Session, project_id: int) -> Project:
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(status_code=404, detail={"code": "ERR_PROJECT_NOT_FOUND", "message": "项目不存在"})
    return project


def get_member_role(db: Session, project_id: int, user_id: int) -> str | None:
    member = (
        db.query(ProjectMember)
        .filter(ProjectMember.project_id == project_id, ProjectMember.user_id == user_id)
        .first()
    )
    return member.role if member else None


def require_project_role(
    db: Session, project_id: int, user: User, allowed: tuple[str, ...] = ("owner", "editor", "viewer")
) -> str:
    project = get_project_or_404(db, project_id)
    if project.owner_id == user.id:
        role = "owner"
    else:
        role = get_member_role(db, project_id, user.id)
    if role is None and user.role == "admin":
        role = "owner"
    if role is None:
        raise HTTPException(status_code=403, detail={"code": "ERR_FORBIDDEN", "message": "无权访问该项目"})
    if role not in allowed:
        raise HTTPException(status_code=403, detail={"code": "ERR_FORBIDDEN", "message": "角色权限不足"})
    return role


def ws_user(token: str = Query(default=""), db: Session = Depends(get_db)) -> User:
    user = user_from_token(token, db)
    if not user:
        raise HTTPException(status_code=401, detail={"code": "ERR_AUTH_REQUIRED", "message": "未登录"})
    return user
