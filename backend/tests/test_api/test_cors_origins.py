"""CORS_ORIGINS: an empty value allows no other web origin, and says nothing about it."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core.config import Settings

BACKEND = Path(__file__).resolve().parents[2]
LAN_COMPOSE = BACKEND.parent / "docker-compose.local.yml"

LISTED = "https://tools.example"
WARNING = "WARNING: CORS_ORIGINS contains localhost origins in production."

# Made-up values that pass the production checks.
PRODUCTION = {
    "ENVIRONMENT": "production",
    "SECRET_KEY": "x" * 40,
    "ENCRYPTION_KEY": "made-up",
    "DATABASE_URL": "postgresql+asyncpg://nobody:made-up@localhost:1/none",
    "FRONTEND_URL": "https://app.example",
}

# Runs in its own process, because the app reads its settings when it is imported.
PROBE = """
import asyncio, json, sys
from httpx import ASGITransport, AsyncClient
from app.main import app

async def main():
    answers = []
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for method, headers in json.loads(sys.argv[1]):
            response = await client.request(method, "/health", headers=headers)
            answers.append([response.status_code, dict(response.headers), response.text])
    print(json.dumps(answers))

asyncio.run(main())
"""


def _production_settings(monkeypatch, origins: str) -> Settings:
    for name, value in {**PRODUCTION, "CORS_ORIGINS": origins}.items():
        monkeypatch.setenv(name, value)
    return Settings(_env_file=None)


def _ask_app(tmp_path, origins: str, *requests):
    """Send requests to the real app, started with CORS_ORIGINS set to ``origins``."""
    done = subprocess.run(
        [sys.executable, "-c", PROBE, json.dumps(requests)],
        cwd=tmp_path,  # no settings file here
        env={
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(BACKEND),
            "PYTHONDONTWRITEBYTECODE": "1",
            **PRODUCTION,
            "CORS_ORIGINS": origins,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1]), done.stderr


def test_lan_compose_file_allows_no_origin_by_default():
    lines = [
        line.strip() for line in LAN_COMPOSE.read_text(encoding="utf-8").splitlines()
    ]
    entries = [line for line in lines if line.startswith("- CORS_ORIGINS=")]
    assert entries == ["- CORS_ORIGINS=${CORS_ORIGINS:-}"]


def test_empty_value_is_an_empty_list_without_a_warning(monkeypatch, capsys):
    settings = _production_settings(monkeypatch, "")
    assert settings.CORS_ORIGINS == []
    assert "CORS_ORIGINS" not in capsys.readouterr().err


def test_localhost_value_still_warns(monkeypatch, capsys):
    settings = _production_settings(monkeypatch, "http://localhost:3000")
    assert settings.CORS_ORIGINS == ["http://localhost:3000"]
    assert WARNING in capsys.readouterr().err


@pytest.mark.parametrize("origin", ["https://other.example", "http://localhost:3000"])
def test_app_with_no_origin_allowed(tmp_path, origin):
    preflight = {"Origin": origin, "Access-Control-Request-Method": "GET"}
    answers, stderr = _ask_app(
        tmp_path, "", ["GET", {}], ["GET", {"Origin": origin}], ["OPTIONS", preflight]
    )
    plain, foreign, asked = answers

    assert plain[0] == 200
    assert json.loads(plain[2])["status"] == "healthy"
    assert "access-control-allow-origin" not in foreign[1]
    assert asked[0] == 400
    assert "access-control-allow-origin" not in asked[1]
    assert "CORS_ORIGINS" not in stderr


def test_app_allows_a_listed_origin(tmp_path):
    """The counterpart: the header the tests above miss is there when it should be."""
    [listed], _ = _ask_app(tmp_path, LISTED, ["GET", {"Origin": LISTED}])
    assert listed[0] == 200
    assert listed[1].get("access-control-allow-origin") == LISTED
