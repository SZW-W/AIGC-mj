from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import get_current_user
from ..models import User
from ..security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from ..utils import serialize

router = APIRouter(prefix="/auth", tags=["认证"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str
    display_name: str = ""


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class RefreshIn(BaseModel):
    refresh_token: str


def _token_payload(user: User) -> dict:
    return {
        "access_token": create_access_token(user.id),
        "refresh_token": create_refresh_token(user.id),
        "token_type": "bearer",
        "user": serialize(user, exclude={"password_hash"}),
    }


@router.post("/register")
def register(payload: RegisterIn, db: Session = Depends(get_db)):
    if len(payload.password) < 6:
        raise HTTPException(status_code=422, detail={"code": "ERR_VALIDATION_FAILED", "message": "密码至少 6 位"})
    exists = db.query(User).filter(User.email == payload.email).first()
    if exists:
        raise HTTPException(status_code=409, detail={"code": "ERR_EMAIL_EXISTS", "message": "邮箱已注册"})
    user = User(
        email=payload.email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name or payload.email.split("@")[0],
        role="user",
        status=1,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return _token_payload(user)


@router.post("/login")
def login(payload: LoginIn, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail={"code": "ERR_AUTH_REQUIRED", "message": "邮箱或密码错误"})
    if not user.status:
        raise HTTPException(status_code=403, detail={"code": "ERR_FORBIDDEN", "message": "账号已停用"})
    return _token_payload(user)


@router.post("/refresh")
def refresh(payload: RefreshIn, db: Session = Depends(get_db)):
    user_id = decode_token(payload.refresh_token, "refresh")
    if not user_id:
        raise HTTPException(status_code=401, detail={"code": "ERR_AUTH_REQUIRED", "message": "刷新令牌无效"})
    user = db.get(User, user_id)
    if not user:
        raise HTTPException(status_code=401, detail={"code": "ERR_AUTH_REQUIRED", "message": "用户不存在"})
    return _token_payload(user)


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    return serialize(user, exclude={"password_hash"})


@router.get("/users")
def search_users(email: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    rows = db.query(User).filter(User.email.like(f"%{email}%")).limit(10).all()
    return [serialize(u, exclude={"password_hash"}) for u in rows]
