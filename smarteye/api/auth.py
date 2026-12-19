"""JWT auth, bcrypt hashing and role checks. Roles: admin / manager / operator."""
from __future__ import annotations

import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from smarteye.db.models import User

log = logging.getLogger(__name__)
ROLES = ("admin", "manager", "operator")
_bearer = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(pw.encode(), hashed.encode())
    except ValueError:
        return False


def jwt_secret(api_cfg: dict) -> str:
    s = os.environ.get("SMARTEYE_JWT_SECRET") or api_cfg.get("jwt_secret")
    if not s:
        log.warning("no JWT secret configured; using a random one (tokens die on restart)")
        s = secrets.token_urlsafe(32)
    return s


def make_token(user: User, secret: str, minutes: int) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    return jwt.encode({"sub": str(user.user_id), "role": user.role, "exp": exp}, secret, algorithm="HS256")


def get_db(request: Request):
    with request.app.state.Session() as db:
        yield db


def current_user(request: Request, token: str | None = Depends(_bearer), db: Session = Depends(get_db)) -> User:
    # ?token= lets <video>/<img> tags (which cannot send headers) load protected media
    token = token or request.query_params.get("token")
    err = HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid or expired token",
                        headers={"WWW-Authenticate": "Bearer"})
    if not token:
        raise err
    try:
        uid = int(jwt.decode(token, request.app.state.jwt_secret, algorithms=["HS256"])["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise err
    user = db.get(User, uid)
    if user is None or not user.is_active:
        raise err
    return user


def require(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "not allowed for role " + user.role)
        return user
    return dep


ANY = require(*ROLES)
ADMIN = require("admin")
STAFF = require("admin", "operator")          # search, review, corrections
AUDIT = require("admin", "manager")
