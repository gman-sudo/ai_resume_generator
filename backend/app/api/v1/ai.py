from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import StreamingResponse
from motor.motor_asyncio import AsyncIOMotorDatabase

from app.api.v1.resumes import get_owned_resume_doc
from app.core.config import get_settings
from app.core.database import get_db
from app.core.rate_limit import limiter
from app.core.sanitize import sanitize_mongo_payload
from app.core.security import get_current_user
from app.models.ai import (
    ATSScoreRequest,
    ATSScoreResponse,
    AutoImproveRequest,
    EnhanceBulletRequest,
    EnhanceBulletResponse,
    TailorJDRequest,
    TailorJDResponse,
)
from app.models.profile import ResumeContent
from app.models.resume import ATSReport, ChangeProposal, TargetJob
from app.services.ai_workflows import (
    enhance_bullet_workflow,
    parse_uploaded_resume_workflow,
    stream_auto_improve_workflow,
    tailor_resume_to_jd_workflow,
)
from app.services.ats_scorer import compute_ats_report, extract_keywords_deterministic
from app.services.document_parser import extract_resume_text, validate_and_read_upload
from app.services.storage import get_storage_backend

router = APIRouter(prefix="/ai", tags=["AI & ATS Services"])
_settings = get_settings()


@router.post("/enhance-bullet", response_model=EnhanceBulletResponse)
@limiter.limit(_settings.rate_limit_ai)
async def enhance_bullet(
    request: Request,
    payload: EnhanceBulletRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
) -> EnhanceBulletResponse:
    return await enhance_bullet_workflow(
        bullet_text=payload.bullet_text,
        role=payload.role,
        company=payload.company,
        target_jd=payload.target_job_description,
        num_variants=payload.num_variants,
    )


@router.post("/tailor-jd", response_model=TailorJDResponse)
@limiter.limit(_settings.rate_limit_ai)
async def tailor_to_jd(
    request: Request,
    payload: TailorJDRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> TailorJDResponse:
    user_id = str(current_user["_id"])
    doc = await get_owned_resume_doc(db, payload.resume_id, user_id)
    content = ResumeContent.model_validate(doc.get("content", {}))

    target_job, ats_report, proposals = await tailor_resume_to_jd_workflow(
        content=content,
        job_description=payload.job_description,
        target_role=payload.target_role,
        target_company=payload.target_company,
    )

    await db.resumes.update_one(
        {"_id": doc["_id"], "userId": user_id},
        {
            "$set": {
                "targetJob": sanitize_mongo_payload(target_job.model_dump(by_alias=True)),
                "atsReport": ats_report.model_dump(by_alias=True),
                "pendingChanges": [p.model_dump(by_alias=True) for p in proposals],
                "updatedAt": datetime.now(UTC),
            }
        },
    )

    return TailorJDResponse(
        resume_id=str(doc["_id"]),
        target_job=target_job,
        ats_report=ats_report,
        pending_changes=proposals,
    )


@router.post("/ats-score", response_model=ATSScoreResponse)
@limiter.limit(_settings.rate_limit_ai)
async def score_ats(
    request: Request,
    payload: ATSScoreRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> ATSScoreResponse:
    user_id = str(current_user["_id"])
    doc = await get_owned_resume_doc(db, payload.resume_id, user_id)
    content = ResumeContent.model_validate(doc.get("content", {}))
    target_job = TargetJob.model_validate(doc.get("targetJob", {}))

    if payload.job_description and payload.job_description.strip():
        keywords, skills = extract_keywords_deterministic(payload.job_description)
        target_job.raw_description = payload.job_description
        target_job.extracted_keywords = keywords
        target_job.required_skills = skills
    else:
        keywords = target_job.extracted_keywords
        skills = target_job.required_skills
        if not keywords and target_job.raw_description:
            keywords, skills = extract_keywords_deterministic(target_job.raw_description)

    ats_report = compute_ats_report(
        content=content,
        jd_keywords=keywords,
        required_skills=skills,
    )

    await db.resumes.update_one(
        {"_id": doc["_id"], "userId": user_id},
        {
            "$set": {
                "targetJob": sanitize_mongo_payload(target_job.model_dump(by_alias=True)),
                "atsReport": ats_report.model_dump(by_alias=True),
                "updatedAt": datetime.now(UTC),
            }
        },
    )

    return ATSScoreResponse(resume_id=str(doc["_id"]), ats_report=ats_report)


@router.post("/auto-improve")
@limiter.limit(_settings.rate_limit_ai)
async def auto_improve_stream(
    request: Request,
    payload: AutoImproveRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> StreamingResponse:
    """Stream multi-step autonomous resume improvement progress & diffs over SSE."""
    user_id = str(current_user["_id"])
    doc = await get_owned_resume_doc(db, payload.resume_id, user_id)
    content = ResumeContent.model_validate(doc.get("content", {}))
    target_job = TargetJob.model_validate(doc.get("targetJob", {}))
    effective_jd = payload.target_job_description or target_job.raw_description or None

    async def _persist_results(
        ats_report: ATSReport,
        proposals: list[ChangeProposal],
        clean_jd: str,
        keywords: list[str],
        skills: list[str],
    ) -> None:
        if clean_jd:
            target_job.raw_description = clean_jd
        target_job.extracted_keywords = keywords
        target_job.required_skills = skills
        await db.resumes.update_one(
            {"_id": doc["_id"], "userId": user_id},
            {
                "$set": {
                    "targetJob": sanitize_mongo_payload(target_job.model_dump(by_alias=True)),
                    "atsReport": ats_report.model_dump(by_alias=True),
                    "pendingChanges": [p.model_dump(by_alias=True) for p in proposals],
                    "updatedAt": datetime.now(UTC),
                }
            },
        )

    event_stream = stream_auto_improve_workflow(
        resume_id=str(doc["_id"]),
        content=content,
        target_jd=effective_jd,
        existing_keywords=target_job.extracted_keywords,
        existing_skills=target_job.required_skills,
        on_complete_callback=_persist_results,
    )

    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/auto-improve/upload")
@limiter.limit(_settings.rate_limit_ai)
async def auto_improve_from_upload_stream(
    request: Request,
    file: UploadFile = File(...),
    title: str = Form(default="Auto-Improved Resume"),
    job_description: str = Form(default=""),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> StreamingResponse:
    """Upload PDF/DOCX, create a tailored resume record, and stream autonomous improvement SSE."""
    data, filename, content_type = await validate_and_read_upload(file)
    raw_text = extract_resume_text(data, filename)
    parsed_content, _ = await parse_uploaded_resume_workflow(raw_text)

    user_id = str(current_user["_id"])
    storage = get_storage_backend()
    await storage.save(
        user_id=user_id,
        folder="uploads",
        filename=filename,
        data=data,
        content_type=content_type,
    )

    now = datetime.now(UTC)
    target_job = TargetJob(raw_description=job_description)
    resume_doc: dict[str, Any] = {
        "userId": user_id,
        "title": title.strip() or "Auto-Improved Resume",
        "templateId": "classic_ats",
        "targetJob": sanitize_mongo_payload(target_job.model_dump(by_alias=True)),
        "content": sanitize_mongo_payload(parsed_content.model_dump(by_alias=True)),
        "atsReport": None,
        "pendingChanges": [],
        "createdAt": now,
        "updatedAt": now,
    }
    insert_res = await db.resumes.insert_one(resume_doc)
    resume_oid = insert_res.inserted_id

    async def _persist_results(
        ats_report: ATSReport,
        proposals: list[ChangeProposal],
        clean_jd: str,
        keywords: list[str],
        skills: list[str],
    ) -> None:
        target_job.raw_description = clean_jd
        target_job.extracted_keywords = keywords
        target_job.required_skills = skills
        await db.resumes.update_one(
            {"_id": resume_oid, "userId": user_id},
            {
                "$set": {
                    "targetJob": sanitize_mongo_payload(target_job.model_dump(by_alias=True)),
                    "atsReport": ats_report.model_dump(by_alias=True),
                    "pendingChanges": [p.model_dump(by_alias=True) for p in proposals],
                    "updatedAt": datetime.now(UTC),
                }
            },
        )

    event_stream = stream_auto_improve_workflow(
        resume_id=str(resume_oid),
        content=parsed_content,
        target_jd=job_description or None,
        on_complete_callback=_persist_results,
    )

    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
