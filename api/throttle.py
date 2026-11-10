"""Limite de tentativas de senha no login e de cadastros repetidos.

Os limites podem ser ajustados por variáveis de ambiente (valores padrão entre parênteses):
LOGIN_MAX_FAILURES_PER_EMAIL (5), LOGIN_MAX_FAILURES_PER_IP (30), LOGIN_LOCK_MINUTES (15),
SIGNUP_MAX_PER_IP_PER_HOUR (10) e TRUST_PROXY_HEADERS (false; "true" usa o X-Forwarded-For do proxy reverso).
"""
import os
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .models import AuthAttempt


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, default)))
    except ValueError:
        return default


def client_ip(request: Request) -> str:
    if os.getenv("TRUST_PROXY_HEADERS", "").strip().lower() in {"1", "true", "yes"}:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded.strip():
            return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "")[:64]


def _count(db: Session, kind: str, since: datetime, *, email: str | None = None, ip: str | None = None) -> int:
    query = select(func.count(AuthAttempt.id)).where(AuthAttempt.kind == kind, AuthAttempt.created_at > since)
    if email is not None:
        query = query.where(AuthAttempt.email == email)
    if ip is not None:
        query = query.where(AuthAttempt.ip == ip)
    return db.scalar(query) or 0


def _blocked(minutes: int) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail=f"Muitas tentativas. Aguarde até {minutes} minutos e tente novamente.",
        headers={"Retry-After": str(minutes * 60)},
    )


def ensure_login_allowed(db: Session, email: str, ip: str) -> None:
    """Barra o login (mesmo com a senha certa) enquanto houver falhas demais na janela de bloqueio."""
    minutes = _int_env("LOGIN_LOCK_MINUTES", 15)
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    if _count(db, "login_failed", since, email=email) >= _int_env("LOGIN_MAX_FAILURES_PER_EMAIL", 5):
        raise _blocked(minutes)
    if ip and _count(db, "login_failed", since, ip=ip) >= _int_env("LOGIN_MAX_FAILURES_PER_IP", 30):
        raise _blocked(minutes)


def record_login_failure(db: Session, email: str, ip: str) -> None:
    db.add(AuthAttempt(kind="login_failed", email=email[:320], ip=ip))
    # Limpeza: nada com mais de um dia interessa para o bloqueio.
    db.execute(delete(AuthAttempt).where(AuthAttempt.created_at < datetime.now(timezone.utc) - timedelta(days=1)))
    db.commit()


def clear_login_failures(db: Session, email: str) -> None:
    db.execute(delete(AuthAttempt).where(AuthAttempt.kind == "login_failed", AuthAttempt.email == email))
    db.commit()


def register_signup_attempt(db: Session, ip: str) -> None:
    """Conta cada pedido de cadastro por IP; barra quando passa do limite por hora."""
    if not ip:
        return
    since = datetime.now(timezone.utc) - timedelta(hours=1)
    if _count(db, "signup", since, ip=ip) >= _int_env("SIGNUP_MAX_PER_IP_PER_HOUR", 10):
        raise _blocked(60)
    db.add(AuthAttempt(kind="signup", email="", ip=ip))
    db.commit()
