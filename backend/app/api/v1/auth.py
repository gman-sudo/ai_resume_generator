from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    get_current_user,
    hash_password,
    hash_token,
    parse_object_id,
    verify_password,
)
from app.models.profile import PersonalInfo, ResumeContent
from app.models.user import (
    AuthTokenResponse,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    UserPublic,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
_settings = get_settings()
_REFRESH_COOKIE_NAME = "refresh_token"


def _to_user_public(user_doc: dict[str, Any]) -> UserPublic:
    return UserPublic(
        id=str(user_doc["_id"]),
        email=user_doc["email"],
        full_name=user_doc["fullName"],
        created_at=user_doc["createdAt"],
    )


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=_REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        max_age=settings.refresh_token_expire_days * 86400,
        path="/",
    )


async def _issue_tokens_for_user(
    db: AsyncIOMotorDatabase[Any],
    user_doc: dict[str, Any],
    response: Response,
    replace_token_hash: str | None = None,
) -> AuthTokenResponse:
    settings = get_settings()
    user_id = str(user_doc["_id"])
    access_token = create_access_token(user_id=user_id, email=user_doc["email"])
    refresh_token, expires_at = create_refresh_token(user_id=user_id)
    new_hash = hash_token(refresh_token)
    now = datetime.now(UTC)

    existing_tokens: list[dict[str, Any]] = list(user_doc.get("refreshTokens", []))
    # Prune expired tokens and rotated token
    kept_tokens = [
        item
        for item in existing_tokens
        if item.get("tokenHash") != replace_token_hash
        and item.get("expiresAt") is not None
        and (
            item["expiresAt"].replace(tzinfo=UTC)
            if item["expiresAt"].tzinfo is None
            else item["expiresAt"]
        )
        > now
    ]
    kept_tokens.append({"tokenHash": new_hash, "expiresAt": expires_at, "createdAt": now})
    # Cap active sessions per user to 10
    kept_tokens = kept_tokens[-10:]

    await db.users.update_one(
        {"_id": user_doc["_id"]},
        {"$set": {"refreshTokens": kept_tokens, "updatedAt": now}},
    )

    _set_refresh_cookie(response, refresh_token)
    return AuthTokenResponse(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=settings.access_token_expire_minutes * 60,
        user=_to_user_public(user_doc),
    )


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit(_settings.rate_limit_auth)
async def register(
    request: Request,
    payload: RegisterRequest,
    response: Response,
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> AuthTokenResponse:
    email_normalized = payload.email.lower().strip()
    existing = await db.users.find_one({"email": email_normalized})
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    now = datetime.now(UTC)
    user_doc: dict[str, Any] = {
        "email": email_normalized,
        "fullName": payload.full_name.strip(),
        "passwordHash": hash_password(payload.password),
        "refreshTokens": [],
        "createdAt": now,
        "updatedAt": now,
    }
    insert_result = await db.users.insert_one(user_doc)
    user_doc["_id"] = insert_result.inserted_id

    # Initialize empty Master Profile for the new user
    initial_content = ResumeContent(
        personal_info=PersonalInfo(
            full_name=user_doc["fullName"],
            email=email_normalized,
        )
    )
    profile_doc = {
        "userId": str(user_doc["_id"]),
        **initial_content.model_dump(by_alias=True),
        "sourceFiles": [],
        "updatedAt": now,
    }
    await db.master_profiles.insert_one(profile_doc)

    return await _issue_tokens_for_user(db, user_doc, response)


@router.post("/login", response_model=AuthTokenResponse)
@limiter.limit(_settings.rate_limit_auth)
async def login(
    request: Request,
    payload: LoginRequest,
    response: Response,
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> AuthTokenResponse:
    email_normalized = payload.email.lower().strip()
    user_doc = await db.users.find_one({"email": email_normalized})
    if user_doc is None or not verify_password(payload.password, user_doc["passwordHash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    return await _issue_tokens_for_user(db, user_doc, response)


@router.post("/refresh", response_model=AuthTokenResponse)
@limiter.limit(_settings.rate_limit_auth)
async def refresh_tokens(
    request: Request,
    response: Response,
    payload: RefreshRequest | None = None,
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> AuthTokenResponse:
    raw_refresh = (payload.refresh_token if payload else None) or request.cookies.get(
        _REFRESH_COOKIE_NAME
    )
    if not raw_refresh:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token is required.",
        )

    decoded = decode_token(raw_refresh, expected_type="refresh")
    user_oid = parse_object_id(decoded["sub"])
    user_doc = await db.users.find_one({"_id": user_oid})
    if user_doc is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found.",
        )

    token_digest = hash_token(raw_refresh)
    stored_hashes = {t.get("tokenHash") for t in user_doc.get("refreshTokens", [])}
    if token_digest not in stored_hashes:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has been revoked or rotated.",
        )

    return await _issue_tokens_for_user(db, user_doc, response, replace_token_hash=token_digest)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    request: Request,
    response: Response,
    payload: LogoutRequest | None = None,
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> None:
    raw_refresh = (payload.refresh_token if payload else None) or request.cookies.get(
        _REFRESH_COOKIE_NAME
    )
    if raw_refresh:
        try:
            decoded = decode_token(raw_refresh, expected_type="refresh")
            user_oid = parse_object_id(decoded["sub"])
            token_digest = hash_token(raw_refresh)
            await db.users.update_one(
                {"_id": user_oid},
                {"$pull": {"refreshTokens": {"tokenHash": token_digest}}},
            )
        except HTTPException:
            pass
    response.delete_cookie(key=_REFRESH_COOKIE_NAME, path="/")


@router.get("/me", response_model=UserPublic)
async def get_me(current_user: dict[str, Any] = Depends(get_current_user)) -> UserPublic:
    return _to_user_public(current_user)
