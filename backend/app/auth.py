"""Signing in, and who is asking.

`Known` is a signed-in person. `Current` is what every page of a customer uses: from then on the request runs as a
database role that sees that customer's rows only, whatever a query asks for.
"""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from psycopg import Connection
from pydantic import BaseModel, Field

from app import two_step
from app.config import settings
from app.db import audit, get_db

COOKIE = "iot_session"
hasher = PasswordHasher()
# Checked when the email is unknown, so response time does not reveal which emails exist.
DUMMY_HASH = hasher.hash("no such user")
WINDOW = timedelta(minutes=15)
# Failures within the window. The first is per person and place, so that a stranger elsewhere cannot lock someone out easily.
MOST_HERE, MOST_PERSON, MOST_PLACE = 5, 30, 60
MOST_CODES_PER_DAY = 50
MOST_FORGOT_PER_HOUR = 3

Db = Annotated[Connection, Depends(get_db)]
router = APIRouter(prefix="/auth", tags=["auth"])


class Session(BaseModel):
    id: str
    user_id: str
    tenant_id: str
    role: str
    two_step: bool = False
    # The organisation asks for two-step sign-in and this person has not set it up yet.
    two_step_needed: bool = False


class Login(BaseModel):
    email: str = Field(max_length=300)
    password: str = Field(max_length=300)
    code: str = Field("", max_length=30)


def _token(request: Request) -> dict | None:
    header = request.headers.get("authorization", "")
    token = header[7:] if header.lower().startswith("bearer ") else request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        return jwt.decode(token, settings().jwt_secret, algorithms=["HS256"], options={"require": ["exp", "sid"]})
    except jwt.InvalidTokenError as exc:
        raise HTTPException(401, "Session expired") from exc


def known(request: Request, db: Db) -> Session:
    claims = _token(request)
    if not claims:
        raise HTTPException(401, "Not signed in")
    # Read each time, so signing out, removing someone's access or changing their role takes effect at once.
    row = db.execute(
        """SELECT s.id::text, s.user_id::text, s.tenant_id::text, r.role, u.totp_secret IS NOT NULL AS two_step,
             t.two_step_required AND u.totp_secret IS NULL AS two_step_needed
           FROM sessions s JOIN users u ON u.id = s.user_id AND u.active JOIN tenants t ON t.id = s.tenant_id
           JOIN user_tenant_roles r ON r.user_id = s.user_id AND r.tenant_id = s.tenant_id
           WHERE s.id = %s AND s.ended_at IS NULL AND s.expires_at > now()""", [claims["sid"]]).fetchone()
    if not row:
        raise HTTPException(401, "Session ended")
    return Session(**row)


Known = Annotated[Session, Depends(known)]


def current(session: Known, db: Db) -> Session:
    if session.two_step_needed:
        raise HTTPException(403, "Set up two-step sign-in first")
    as_customer(db, session.tenant_id)
    return session


def signed_in(request: Request, db) -> Session:
    """For the live updates, which hold no database connection while they are open."""
    return current(known(request, db), db)


def as_customer(db, tenant_id: str) -> None:
    """Until the end of the transaction."""
    db.execute("SELECT set_config('app.tenant', %s, true), set_config('role', 'iot_api', true)", [str(tenant_id)])


Current = Annotated[Session, Depends(current)]


def allow(*roles: str, who=current):
    def check(session: Annotated[Session, Depends(who)]) -> Session:
        if session.role not in roles:
            raise HTTPException(403, "Your role does not allow this")
        return session
    return Depends(check)


Admin = Annotated[Session, allow("admin")]
Manager = Annotated[Session, allow("admin", "manager")]
Operator = Annotated[Session, allow("admin", "manager", "operator")]
Technician = Annotated[Session, allow("admin", "manager", "operator", "technician")]


# Signing in ---------------------------------------------------------------------------------------------------------


def place(request: Request) -> str:
    """The caller's address. Only as many forwarding servers as we run ourselves are believed."""
    count, passed = settings().proxies, request.headers.get("x-forwarded-for", "").split(",")
    if count and len(passed) >= count and passed[-count].strip():
        return passed[-count].strip()[:64]
    return request.client.host if request.client else ""


def fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def tidy(email: str) -> str:
    return email.strip().lower()


def _blocked(db, email_hash: str, ip: str) -> bool:
    n = db.execute(
        """SELECT count(*) FILTER (WHERE email_hash = %(e)s AND ip = %(ip)s AND recent) AS here,
             count(*) FILTER (WHERE email_hash = %(e)s AND recent) AS person, count(*) FILTER (WHERE ip = %(ip)s AND recent) AS place,
             count(*) FILTER (WHERE email_hash = %(e)s AND kind = 'code') AS codes
           FROM (SELECT *, at > now() - %(w)s AS recent FROM sign_in_failures
                 WHERE (email_hash = %(e)s OR ip = %(ip)s) AND at > now() - interval '1 day' AND kind <> 'forgot') f""",
        {"e": email_hash, "ip": ip, "w": WINDOW}).fetchone()
    return (n["here"] >= MOST_HERE or n["person"] >= MOST_PERSON or n["place"] >= MOST_PLACE
            or n["codes"] >= MOST_CODES_PER_DAY)


def one_at_a_time(db, email_hash: str) -> None:
    """Many guesses sent at the same moment would otherwise all be let through before the first is counted."""
    db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [email_hash])


def refuse(status: int, detail: str, **headers) -> JSONResponse:
    """Unlike an exception this keeps what the request wrote, such as the failure to be counted."""
    return JSONResponse({"detail": detail}, status, headers)


def right_password(hashed: str, password: str) -> bool:
    try:
        return hasher.verify(hashed, password)
    except VerificationError:
        return False


def start_session(db, user_id, tenant_id, request: Request) -> tuple[str, timedelta]:
    lifetime = timedelta(hours=settings().session_hours)
    ends = datetime.now(UTC) + lifetime
    row = db.execute("INSERT INTO sessions (user_id, tenant_id, expires_at, ip, agent) VALUES (%s,%s,%s,%s,%s) RETURNING id",
                     [user_id, tenant_id, ends, place(request), request.headers.get("user-agent", "")[:300]]).fetchone()
    return jwt.encode({"sid": str(row["id"]), "exp": ends}, settings().jwt_secret, algorithm="HS256"), lifetime


@router.post("/login")
def login(body: Login, request: Request, response: Response, db: Db):
    email, ip = tidy(body.email), place(request)
    who = fingerprint(email)
    one_at_a_time(db, who)
    if _blocked(db, who, ip):
        return refuse(429, "Too many attempts. Try again in 15 minutes", **{"Retry-After": "900"})
    user = db.execute(
        """SELECT u.*, r.tenant_id FROM users u JOIN user_tenant_roles r ON r.user_id = u.id
           WHERE u.email = %s AND u.active ORDER BY r.tenant_id LIMIT 1""", [email]).fetchone()

    def wrong(kind: str, detail: str):
        db.execute("INSERT INTO sign_in_failures (email_hash, ip, kind) VALUES (%s,%s,%s)", [who, ip, kind])
        if user:
            audit(db, user["tenant_id"], user["id"], "login.failed", detail={"wrong": kind, "ip": ip})
        return refuse(401, detail)

    if not right_password(user["password_hash"] if user else DUMMY_HASH, body.password) or not user:
        return wrong("password", "Wrong email or password")
    recovery = False
    if user["totp_secret"]:
        if not body.code.strip():
            return refuse(401, "Code needed")
        used = two_step.accept(db, user, body.code)
        if not used:
            return wrong("code", "Wrong code")
        recovery = used == "recovery"
    db.execute("DELETE FROM sign_in_failures WHERE email_hash = %s AND ip = %s", [who, ip])
    token, lifetime = start_session(db, user["id"], user["tenant_id"], request)
    response.set_cookie(COOKIE, token, max_age=int(lifetime.total_seconds()), httponly=True, samesite="lax",
                        secure=settings().environment != "development")
    audit(db, user["tenant_id"], user["id"], "login", detail={"ip": ip} | ({"recovery_code": True} if recovery else {}))
    return {"access_token": token, "token_type": "bearer"}


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: Db):
    response.delete_cookie(COOKIE)
    try:
        claims = _token(request)
    except HTTPException:
        return
    if claims:
        ended = db.execute("UPDATE sessions SET ended_at = now() WHERE id = %s AND ended_at IS NULL RETURNING user_id, tenant_id",
                           [claims["sid"]]).fetchone()
        if ended:
            audit(db, ended["tenant_id"], ended["user_id"], "logout")


@router.get("/me")
def me(session: Known, db: Db):
    return db.execute(
        """SELECT u.id, u.name, u.email, %s AS role, t.name_en AS tenant_en, t.name_ar AS tenant_ar, %s AS two_step,
             %s AS two_step_needed FROM users u, tenants t WHERE u.id = %s AND t.id = %s""",
        [session.role, session.two_step, session.two_step_needed, session.user_id, session.tenant_id]).fetchone()
