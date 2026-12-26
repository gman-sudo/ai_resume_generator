from __future__ import annotations

from datetime import datetime

from pydantic import EmailStr, Field

from app.models.base import CamelModel


class RegisterRequest(CamelModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)


class LoginRequest(CamelModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(CamelModel):
    refresh_token: str | None = Field(
        default=None,
        description="Optional when sent via HttpOnly refresh_token cookie.",
    )


class LogoutRequest(CamelModel):
    refresh_token: str | None = Field(
        default=None,
        description="Optional when sent via HttpOnly refresh_token cookie.",
    )


class UserPublic(CamelModel):
    id: str
    email: EmailStr
    full_name: str
    created_at: datetime


class AuthTokenResponse(CamelModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int = Field(description="Access token lifetime in seconds.")
    user: UserPublic
