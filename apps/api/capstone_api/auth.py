from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
import logging
import secrets
import time
from typing import Annotated

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy import case, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import settings
from .db import db_dependency
from .errors import error
from .models import AuthSession, LoginLimit, User, now
from .schemas import ChangePassword, Login, LoginResponse, Profile, Register, UserResponse

log = logging.getLogger("capstone.auth")
router = APIRouter(prefix="/auth", tags=["akun"])
db_dep = Annotated[Session, Depends(db_dependency)]
hasher = PasswordHasher()
dummy_hash = hasher.hash(secrets.token_urlsafe(32))


def digest(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def verify(stored: str, supplied: str) -> bool:
    try:
        return hasher.verify(stored, supplied)
    except (InvalidHashError, VerificationError):
        return False


def check_service(token: Annotated[str | None, Header(alias="X-Service-Token")] = None):
    configured = settings().api_service_token
    if configured and not secrets.compare_digest(token or "", configured):
        raise error(403, "service_access_denied", "Akses layanan ditolak")


@dataclass(frozen=True)
class ActiveSession:
    user: User
    token_digest: str
    created_at: datetime
    expires_at: datetime
    remember: bool


def active_session(
    db: db_dep, authorization: Annotated[str | None, Header()] = None,
) -> ActiveSession:
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 100:
        raise error(401, "session_required", "Masuk untuk melanjutkan")
    hashed = digest(token)
    row = db.execute(
        select(User, AuthSession.created_at, AuthSession.expires_at, AuthSession.remember)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.token_digest == hashed, AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now(),
        )
    ).one_or_none()
    if not row:
        raise error(401, "session_expired", "Sesi berakhir. Silakan masuk kembali.")
    return ActiveSession(row[0], hashed, row[1], row[2], row[3])


active_dep = Annotated[ActiveSession, Depends(active_session)]


def researcher(auth: active_dep) -> ActiveSession:
    if auth.user.role != "researcher":
        raise error(403, "researcher_required", "Fitur ini tersedia untuk pengelola penelitian")
    return auth


researcher_dep = Annotated[ActiveSession, Depends(researcher)]


def rate_limit(db: Session, key: str, limit: int, seconds: int) -> None:
    current = now()
    end = current + timedelta(seconds=seconds)
    statement = insert(LoginLimit).values(
        key=digest(key), window_end=end, attempts=1
    )
    row = db.execute(statement.on_conflict_do_update(
        index_elements=[LoginLimit.key],
        set_={
            "attempts": case((LoginLimit.window_end <= current, 1), else_=LoginLimit.attempts + 1),
            "window_end": case((LoginLimit.window_end <= current, end), else_=LoginLimit.window_end),
        },
    ).returning(LoginLimit.attempts, LoginLimit.window_end)).one()
    db.commit()
    if row.attempts > limit:
        remaining = max(1, int(row.window_end.timestamp() - time.time()))
        raise error(429, "too_many_attempts", "Terlalu banyak percobaan. Silakan coba lagi nanti.",
                    {"Retry-After": str(remaining)})


def clear_limits(db: Session, *keys: str) -> None:
    db.execute(delete(LoginLimit).where(LoginLimit.key.in_([digest(key) for key in keys])))


def address(request: Request) -> str | None:
    forwarded = request.headers.get("x-client-ip", "")
    if settings().api_service_token and forwarded:
        return forwarded[:128]
    if settings().app_env == "production":
        # The peer is the BFF here, so its address would put every visitor in one bucket.
        log.warning("X-Client-IP tidak tersedia; batas per alamat dilewati")
        return None
    return request.client.host if request.client else "unknown"


@router.post("/register", status_code=201, response_model=UserResponse)
def register(body: Register, request: Request, db: db_dep):
    if visitor := address(request):
        rate_limit(db, f"register:{visitor}", 20, 900)
    user = User(email=body.email, name=body.name, password_hash=hasher.hash(body.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise error(409, "email_in_use", "Email sudah terdaftar") from exc
    return user


@router.post("/login", response_model=LoginResponse)
def login(body: Login, request: Request, db: db_dep):
    visitor = address(request)
    if visitor:
        rate_limit(db, f"login-ip:{visitor}", 60, 900)
    # The strict limit is per visitor so that guessing elsewhere cannot lock the owner out.
    attempts = (f"login-visitor:{body.email}:{visitor}", f"login-email:{body.email}")
    rate_limit(db, attempts[0], 12, 600)
    rate_limit(db, attempts[1], 100, 600)
    user = db.scalar(select(User).where(User.email == body.email).with_for_update())
    verified = verify(user.password_hash if user else dummy_hash, body.password)
    if not user or not verified:
        raise error(401, "invalid_credentials", "Email atau password salah")
    if hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hasher.hash(body.password)
    clear_limits(db, *attempts)
    token = secrets.token_urlsafe(32)
    config = settings()
    ttl = config.remember_session_ttl_seconds if body.remember else config.session_ttl_seconds
    expires_at = now() + timedelta(seconds=ttl)
    db.add(AuthSession(token_digest=digest(token), user_id=user.id, expires_at=expires_at, remember=body.remember))
    db.commit()
    return {"token": token, "user": UserResponse.model_validate(user), "expires_at": expires_at,
            "remember": body.remember}


@router.post("/logout", status_code=204)
def logout(auth: active_dep, db: db_dep):
    db.execute(update(AuthSession).where(AuthSession.token_digest == auth.token_digest)
               .values(revoked_at=now()))
    db.commit()
    return Response(status_code=204)


@router.get("/me", response_model=UserResponse)
def me(auth: active_dep, db: db_dep, response: Response):
    # Sesi "Ingat saya" diperpanjang saat aplikasi dibuka, paling sering sekali sehari.
    if auth.remember:
        renewed = now() + timedelta(seconds=settings().remember_session_ttl_seconds)
        if renewed - auth.expires_at >= timedelta(days=1):
            db.execute(update(AuthSession).where(
                AuthSession.token_digest == auth.token_digest, AuthSession.revoked_at.is_(None),
            ).values(expires_at=renewed))
            db.commit()
            response.headers["X-Session-Expires"] = renewed.isoformat()
    return auth.user


@router.patch("/me", response_model=UserResponse)
def update_profile(body: Profile, auth: active_dep, db: db_dep):
    auth.user.name = body.name
    db.commit()
    return auth.user


@router.post("/change-password", status_code=204)
def change_password(body: ChangePassword, auth: active_dep, db: db_dep):
    attempts = f"change-password:{auth.user.id}"
    rate_limit(db, attempts, 5, 900)
    user = db.scalar(
        select(User).where(User.id == auth.user.id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if not verify(user.password_hash, body.current_password):
        raise error(422, "password_incorrect", "Password saat ini salah")
    user.password_hash = hasher.hash(body.new_password)
    clear_limits(db, attempts)
    db.execute(update(AuthSession).where(
        AuthSession.user_id == user.id, AuthSession.token_digest != auth.token_digest,
        AuthSession.revoked_at.is_(None),
    ).values(revoked_at=now()))
    db.commit()
    return Response(status_code=204)
