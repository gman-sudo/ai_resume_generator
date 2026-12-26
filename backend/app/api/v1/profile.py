from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.sanitize import sanitize_mongo_payload
from app.core.security import get_current_user
from app.models.profile import (
    MasterProfileResponse,
    MasterProfileUpdate,
    ParsedUploadResponse,
    PersonalInfo,
    ResumeContent,
    SourceFileRecord,
)
from app.services.ai_workflows import parse_uploaded_resume_workflow
from app.services.document_parser import extract_resume_text, validate_and_read_upload
from app.services.storage import get_storage_backend

router = APIRouter(prefix="/profile", tags=["Master Profile"])
_settings = get_settings()


async def get_or_create_master_profile(
    db: AsyncIOMotorDatabase[Any],
    user: dict[str, Any],
) -> dict[str, Any]:
    user_id = str(user["_id"])
    doc = await db.master_profiles.find_one({"userId": user_id})
    if doc is not None:
        return doc

    now = datetime.now(UTC)
    initial = ResumeContent(
        personal_info=PersonalInfo(
            full_name=user.get("fullName", ""),
            email=user.get("email", ""),
        )
    )
    new_doc: dict[str, Any] = {
        "userId": user_id,
        **initial.model_dump(by_alias=True),
        "sourceFiles": [],
        "updatedAt": now,
    }
    res = await db.master_profiles.insert_one(new_doc)
    new_doc["_id"] = res.inserted_id
    return new_doc


def _doc_to_profile_response(doc: dict[str, Any]) -> MasterProfileResponse:
    return MasterProfileResponse.model_validate(
        {
            "id": str(doc["_id"]),
            "userId": doc["userId"],
            "personalInfo": doc.get("personalInfo", {}),
            "summary": doc.get("summary", ""),
            "experience": doc.get("experience", []),
            "education": doc.get("education", []),
            "projects": doc.get("projects", []),
            "skills": doc.get("skills", []),
            "certifications": doc.get("certifications", []),
            "sourceFiles": doc.get("sourceFiles", []),
            "updatedAt": doc.get("updatedAt", datetime.now(UTC)),
        }
    )


@router.get("", response_model=MasterProfileResponse)
async def get_profile(
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> MasterProfileResponse:
    doc = await get_or_create_master_profile(db, current_user)
    return _doc_to_profile_response(doc)


@router.put("", response_model=MasterProfileResponse)
async def update_profile(
    payload: MasterProfileUpdate,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> MasterProfileResponse:
    doc = await get_or_create_master_profile(db, current_user)
    sanitized = sanitize_mongo_payload(payload.model_dump(by_alias=True))
    now = datetime.now(UTC)
    await db.master_profiles.update_one(
        {"_id": doc["_id"], "userId": str(current_user["_id"])},
        {"$set": {**sanitized, "updatedAt": now}},
    )
    updated = await db.master_profiles.find_one({"_id": doc["_id"]})
    assert updated is not None
    return _doc_to_profile_response(updated)


@router.post("/upload", response_model=ParsedUploadResponse)
@limiter.limit(_settings.rate_limit_ai)
async def upload_and_parse_resume(
    request: Request,
    file: UploadFile = File(...),
    save: bool = Query(
        default=False,
        description="If true, overwrites the user's master profile with the parsed content.",
    ),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> ParsedUploadResponse:
    data, filename, content_type = await validate_and_read_upload(file)
    raw_text = extract_resume_text(data, filename)
    parsed_content, pii_redacted_count = await parse_uploaded_resume_workflow(raw_text)

    user_id = str(current_user["_id"])
    storage = get_storage_backend()
    storage_key = await storage.save(
        user_id=user_id,
        folder="uploads",
        filename=filename,
        data=data,
        content_type=content_type,
    )
    source_record = SourceFileRecord(
        filename=filename,
        storage_key=storage_key,
        content_type=content_type,
        size_bytes=len(data),
    )

    doc = await get_or_create_master_profile(db, current_user)
    now = datetime.now(UTC)
    update_ops: dict[str, Any] = {
        "$push": {"sourceFiles": source_record.model_dump(by_alias=True)},
        "$set": {"updatedAt": now},
    }
    if save:
        sanitized_content = sanitize_mongo_payload(parsed_content.model_dump(by_alias=True))
        update_ops["$set"].update(sanitized_content)

    await db.master_profiles.update_one(
        {"_id": doc["_id"], "userId": user_id},
        update_ops,
    )

    return ParsedUploadResponse(
        parsed_profile=parsed_content,
        saved=save,
        source_file=source_record,
        pii_redacted_count=pii_redacted_count,
    )
