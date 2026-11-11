"""Versão visível: API e arquivos do site precisam declarar a mesma."""
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api import routes
from api.version import APP_RELEASED, APP_VERSION

ROOT = Path(__file__).resolve().parent.parent


def test_version_endpoint_is_public():
    app = FastAPI()
    app.include_router(routes.router, prefix="/api")
    response = TestClient(app).get("/api/version")
    assert response.status_code == 200 and response.json() == {"version": APP_VERSION, "released": APP_RELEASED}


def test_site_and_api_declare_the_same_version():
    js = (ROOT / "js" / "app.js").read_text(encoding="utf-8")
    assert re.search(rf"const APP_VERSION = '{re.escape(APP_VERSION)}';", js), "js/app.js e api/version.py estão com versões diferentes"
    assert re.search(rf"const APP_RELEASED = '{re.escape(APP_RELEASED)}';", js)
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    assert html.count(f"MonitorProjetos v{APP_VERSION}") == 2 and "v.1.008" not in html
