from __future__ import annotations

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register_user


@pytest.mark.asyncio
async def test_auth_lifecycle_and_token_rotation(client: AsyncClient) -> None:
    # Register
    reg = await register_user(client, email="alice@example.com", full_name="Alice Coder")
    assert reg["tokenType"] == "bearer"
    assert reg["user"]["email"] == "alice@example.com"
    access_token = reg["accessToken"]
    refresh_token = reg["refreshToken"]

    # Duplicate email -> 409
    dup = await client.post(
        "/api/v1/auth/register",
        json={"email": "ALICE@example.com", "password": "StrongPass123!", "fullName": "Alice"},
    )
    assert dup.status_code == 409

    # /me with access token
    me = await client.get("/api/v1/auth/me", headers=auth_headers(access_token))
    assert me.status_code == 200
    assert me.json()["email"] == "alice@example.com"

    # Bad login -> 401
    bad_login = await client.post(
        "/api/v1/auth/login",
        json={"email": "alice@example.com", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401

    # Refresh rotation
    refreshed = await client.post("/api/v1/auth/refresh", json={"refreshToken": refresh_token})
    assert refreshed.status_code == 200
    new_refresh = refreshed.json()["refreshToken"]
    assert new_refresh != refresh_token

    # Reusing already-rotated refresh token must fail
    reused = await client.post("/api/v1/auth/refresh", json={"refreshToken": refresh_token})
    assert reused.status_code == 401

    # Logout revokes current refresh token
    logout = await client.post("/api/v1/auth/logout", json={"refreshToken": new_refresh})
    assert logout.status_code == 204

    after_logout = await client.post("/api/v1/auth/refresh", json={"refreshToken": new_refresh})
    assert after_logout.status_code == 401


@pytest.mark.asyncio
async def test_strict_ownership_isolation(client: AsyncClient) -> None:
    user_a = await register_user(client, email="usera@example.com", full_name="User A")
    user_b = await register_user(client, email="userb@example.com", full_name="User B")

    headers_a = auth_headers(user_a["accessToken"])
    headers_b = auth_headers(user_b["accessToken"])

    created = await client.post(
        "/api/v1/resumes",
        json={"title": "User A Private Resume", "templateId": "classic_ats"},
        headers=headers_a,
    )
    assert created.status_code == 201
    resume_id = created.json()["id"]

    # User B must receive 404 on read, update, delete, export, and AI tailor
    assert (await client.get(f"/api/v1/resumes/{resume_id}", headers=headers_b)).status_code == 404
    assert (
        await client.put(
            f"/api/v1/resumes/{resume_id}",
            json={"title": "Hijacked"},
            headers=headers_b,
        )
    ).status_code == 404
    assert (
        await client.delete(f"/api/v1/resumes/{resume_id}", headers=headers_b)
    ).status_code == 404
    assert (
        await client.post(f"/api/v1/resumes/{resume_id}/export/pdf", headers=headers_b)
    ).status_code == 404
    assert (
        await client.post(
            "/api/v1/ai/tailor-jd",
            json={
                "resumeId": resume_id,
                "jobDescription": "Looking for a Python FastAPI backend engineer with MongoDB.",
            },
            headers=headers_b,
        )
    ).status_code == 404
