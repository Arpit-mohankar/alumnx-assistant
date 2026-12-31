"""Signed cookies: one identifies a guest, the other an admin."""
import hashlib
import hmac
import time
from uuid import UUID

from fastapi import HTTPException, Request, Response

from . import db
from .config import ADMIN_PASSWORD, APP_SECRET

GUEST, ADMIN = "guest", "admin"
GUEST_SECONDS = 180 * 24 * 3600
ADMIN_SECONDS = 12 * 3600


def sign(kind: str, value: str) -> str:
    # kind is part of the signature, so a guest cookie can never pass as an admin one.
    mac = hmac.new(APP_SECRET.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()
    return f"{value}.{mac}"


def verify(kind: str, cookie: str | None) -> str | None:
    value, _, _ = (cookie or "").rpartition(".")
    return value if value and hmac.compare_digest(sign(kind, value).encode(), cookie.encode()) else None


def _set(response: Response, request: Request, name: str, value: str, seconds: int) -> None:
    secure = request.url.hostname not in ("localhost", "127.0.0.1", "testserver")
    response.set_cookie(name, sign(name, value), max_age=seconds, httponly=True, samesite="lax", secure=secure, path="/")


def current_guest(request: Request) -> UUID | None:
    value = verify(GUEST, request.cookies.get(GUEST))
    return UUID(value) if value else None


def require_guest(request: Request) -> UUID:
    guest = current_guest(request)
    if not guest:
        raise HTTPException(401, "Please reload the page to start a chat.")
    return guest


def ensure_guest(request: Request, response: Response) -> UUID:
    guest = current_guest(request)
    if guest and db.one("select 1 from guests where id = %s", (guest,)):
        return guest
    guest = db.one("insert into guests default values returning id")["id"]
    _set(response, request, GUEST, str(guest), GUEST_SECONDS)
    return guest


def admin_login(request: Request, response: Response, password: str) -> None:
    if not hmac.compare_digest(password.encode(), ADMIN_PASSWORD.encode()):
        time.sleep(1)  # slows down guessing
        raise HTTPException(401, "That password is not right.")
    _set(response, request, ADMIN, str(int(time.time()) + ADMIN_SECONDS), ADMIN_SECONDS)


def is_admin(request: Request) -> bool:
    value = verify(ADMIN, request.cookies.get(ADMIN))
    return bool(value) and int(value) > time.time()


def require_admin(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(401, "Please sign in.")
