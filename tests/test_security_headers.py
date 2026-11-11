"""Cabeçalhos de segurança nas respostas da API e estilos locais no site."""
import re
from pathlib import Path

from fastapi.testclient import TestClient

from api import main

ROOT = Path(__file__).resolve().parent.parent


def test_api_responses_carry_security_headers(monkeypatch):
    monkeypatch.setattr(main, "initialize_database", lambda: None)
    with TestClient(main.app) as client:
        response = client.get("/api/auth/me")  # 401: os cabeçalhos valem inclusive para erros
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_site_does_not_depend_on_external_hosts():
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert not re.search(r'(src|href)="https?://', html), "index.html não pode carregar recursos de outros sites"
    css = (ROOT / "css" / "styles.css").read_text(encoding="utf-8")
    assert "googleapis" not in css and "gstatic" not in css
    assert (ROOT / "css" / "tailwind.css").stat().st_size > 5000
    for weight in (400, 500, 600, 700):
        assert (ROOT / "css" / "fonts" / f"inter-latin-{weight}-normal.woff2").exists()


def test_every_tailwind_class_used_in_the_markup_is_compiled():
    """Se alguém usar uma classe nova, é preciso rodar `npm run build:css` antes de publicar."""
    compiled = (ROOT / "css" / "tailwind.css").read_text(encoding="utf-8")
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    samples = set(re.findall(r'class="([^"]+)"', html))
    missing = []
    for value in samples:
        for token in value.split():
            if re.fullmatch(r"(?:[a-z-]+:)?(?:bg|text|border|rounded|p|px|py|gap|w|h)-[a-z0-9-]+", token) and "[" not in token:
                name = token.split(":")[-1]
                if name not in compiled.replace("\\", ""):
                    missing.append(token)
    assert not missing, f"classes sem CSS compilado: {sorted(set(missing))[:10]}"
