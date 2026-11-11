"""A chave JWT vem sempre do ambiente: sem ela (ou fraca), a API não assina nem valida tokens."""
import pytest

from api import security


@pytest.mark.parametrize("value", [None, "", "curta", "g" * 64, "ab" * 31])
def test_missing_or_weak_secret_is_refused(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    else:
        monkeypatch.setenv("JWT_SECRET_KEY", value)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        security.create_access_token("u1")


def test_old_default_key_no_longer_signs_tokens(monkeypatch):
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError):
        security.create_access_token("u1")


def test_valid_secret_round_trip(monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "cd" * 32)
    token = security.create_access_token("u1", 3)
    assert security._decode_access_token(token) == ("u1", 3)
    monkeypatch.setenv("JWT_SECRET_KEY", "ef" * 32)  # chave trocada: o token antigo é recusado
    assert security._decode_access_token(token) is None


def test_startup_fails_without_secret(monkeypatch):
    from api import database
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        database.initialize_database()
