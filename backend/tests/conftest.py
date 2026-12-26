from __future__ import annotations

from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

from app.core.config import get_settings
from app.core.database import db_manager
from app.core.rate_limit import limiter
from app.main import app


@pytest.fixture(autouse=True)
def test_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Configure isolated test env with offline mock LLM, local tmp storage, and disabled rate limits."""
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LLM_PROVIDER", "mock")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    monkeypatch.setenv("LOCAL_STORAGE_DIR", str(tmp_path / "storage"))
    monkeypatch.setenv("RATE_LIMIT_ENABLED", "false")
    get_settings.cache_clear()
    limiter.enabled = False


@pytest.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    mock_client = AsyncMongoMockClient()
    mock_db = mock_client["ai_resume_generator_test"]
    db_manager.set_database(mock_db)
    await db_manager.ensure_indexes()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client

    db_manager.db = None
    mock_client.close()


async def register_user(
    client: AsyncClient,
    email: str = "gagan@example.com",
    password: str = "StrongPass123!",
    full_name: str = "Gagan Dev",
) -> dict[str, Any]:
    res = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "fullName": full_name},
    )
    assert res.status_code == 201, res.text
    return res.json()


def auth_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}
