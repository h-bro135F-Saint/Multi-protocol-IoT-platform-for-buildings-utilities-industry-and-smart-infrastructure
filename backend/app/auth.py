from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import Connection
from pydantic import BaseModel

from app.config import settings
from app.db import audit, get_db

COOKIE = "iot_session"
hasher = PasswordHasher()
# Checked when the email is unknown, so response time does not reveal which emails exist.
DUMMY_HASH = hasher.hash("no such user")

Db = Annotated[Connection, Depends(get_db)]
router = APIRouter(prefix="/auth", tags=["auth"])


class Session(BaseModel):
    user_id: str
    tenant_id: str
    role: str


class Login(BaseModel):
    email: str
    password: str


def current(request: Request, db: Db) -> Session:
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Not signed in")
    try:
        claims = jwt.decode(token, settings().jwt_secret, algorithms=["HS256"],
                            options={"require": ["exp", "sub", "tenant"]})
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "Session expired") from exc
    # The role is read each time, so removing someone's access takes effect at once.
    row = db.execute(
        """SELECT r.role FROM user_tenant_roles r JOIN users u ON u.id = r.user_id
           WHERE r.user_id = %s AND r.tenant_id = %s AND u.active""", [claims["sub"], claims["tenant"]]).fetchone()
    if not row:
        raise HTTPException(401, "Access removed")
    return Session(user_id=claims["sub"], tenant_id=claims["tenant"], role=row["role"])


Current = Annotated[Session, Depends(current)]


def allow(*roles: str):
    def check(session: Current) -> Session:
        if session.role not in roles:
            raise HTTPException(403, "Your role does not allow this")
        return session
    return Depends(check)


Admin = Annotated[Session, allow("admin")]
Manager = Annotated[Session, allow("admin", "manager")]
Operator = Annotated[Session, allow("admin", "manager", "operator")]
Technician = Annotated[Session, allow("admin", "manager", "operator", "technician")]


@router.post("/login")
def login(body: Login, response: Response, db: Db):
    user = db.execute("SELECT * FROM users WHERE email = %s AND active", [body.email.strip().lower()]).fetchone()
    try:
        hasher.verify(user["password_hash"] if user else DUMMY_HASH, body.password)
    except VerificationError as exc:
        raise HTTPException(401, "Wrong email or password") from exc
    member = user and db.execute("SELECT tenant_id FROM user_tenant_roles WHERE user_id = %s ORDER BY tenant_id",
                                 [user["id"]]).fetchone()
    if not member:
        raise HTTPException(401, "Wrong email or password")
    lifetime = timedelta(hours=settings().session_hours)
    token = jwt.encode({"sub": str(user["id"]), "tenant": str(member["tenant_id"]),
                        "exp": datetime.now(UTC) + lifetime}, settings().jwt_secret, algorithm="HS256")
    response.set_cookie(COOKIE, token, max_age=int(lifetime.total_seconds()), httponly=True, samesite="lax",
                        secure=settings().environment != "development")
    audit(db, member["tenant_id"], user["id"], "login")
    return {"access_token": token, "token_type": "bearer"}


@router.post("/logout", status_code=204)
def logout(response: Response):
    response.delete_cookie(COOKIE)


@router.get("/me")
def me(session: Current, db: Db):
    return db.execute(
        """SELECT u.id, u.name, u.email, %s AS role, t.name_en AS tenant_en, t.name_ar AS tenant_ar
           FROM users u, tenants t WHERE u.id = %s AND t.id = %s""",
        [session.role, session.user_id, session.tenant_id]).fetchone()
