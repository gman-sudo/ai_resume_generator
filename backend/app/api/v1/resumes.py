from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import HTMLResponse
from motor.motor_asyncio import AsyncIOMotorDatabase
from pymongo import DESCENDING

from app.api.v1.profile import get_or_create_master_profile
from app.core.database import get_db
from app.core.sanitize import sanitize_mongo_payload
from app.core.security import get_current_user, parse_object_id
from app.models.profile import ResumeContent
from app.models.resume import (
    ApplyChangesRequest,
    ChangeProposal,
    ResumeCreateRequest,
    ResumeResponse,
    ResumeSummaryResponse,
    ResumeUpdateRequest,
    TargetJob,
    TemplateId,
)
from app.services.ats_scorer import compute_ats_report
from app.services.pdf_generator import render_resume_html, render_resume_pdf

router = APIRouter(prefix="/resumes", tags=["Tailored Resumes & Export"])


def doc_to_resume_response(doc: dict[str, Any]) -> ResumeResponse:
    return ResumeResponse.model_validate(
        {
            "id": str(doc["_id"]),
            "userId": doc["userId"],
            "title": doc["title"],
            "templateId": doc.get("templateId", "classic_ats"),
            "targetJob": doc.get("targetJob", {}),
            "content": doc.get("content", {}),
            "atsReport": doc.get("atsReport"),
            "pendingChanges": doc.get("pendingChanges", []),
            "createdAt": doc["createdAt"],
            "updatedAt": doc["updatedAt"],
        }
    )


async def get_owned_resume_doc(
    db: AsyncIOMotorDatabase[Any],
    resume_id: str,
    user_id: str,
) -> dict[str, Any]:
    oid = parse_object_id(resume_id)
    doc = await db.resumes.find_one({"_id": oid, "userId": user_id})
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Resume not found.",
        )
    return doc


def _apply_change_to_content(content: ResumeContent, change: ChangeProposal) -> bool:
    """Apply an accepted ChangeProposal in-place using stable entry/bullet UUIDs."""
    if change.section == "summary":
        content.summary = change.after
        return True

    if change.section == "experience":
        for exp in content.experience:
            if change.entry_id and exp.id != change.entry_id:
                continue
            for bullet in exp.bullets:
                if (change.bullet_id and bullet.id == change.bullet_id) or (
                    not change.bullet_id and bullet.text.strip() == change.before.strip()
                ):
                    bullet.text = change.after
                    return True
        return False

    if change.section == "projects":
        for proj in content.projects:
            if change.entry_id and proj.id != change.entry_id:
                continue
            for bullet in proj.bullets:
                if (change.bullet_id and bullet.id == change.bullet_id) or (
                    not change.bullet_id and bullet.text.strip() == change.before.strip()
                ):
                    bullet.text = change.after
                    return True
        return False

    if change.section == "education":
        for edu in content.education:
            if change.entry_id and edu.id != change.entry_id:
                continue
            for item in edu.highlights:
                if (change.bullet_id and item.id == change.bullet_id) or (
                    not change.bullet_id and item.text.strip() == change.before.strip()
                ):
                    item.text = change.after
                    return True
        return False

    if change.section == "skills":
        for skill_group in content.skills:
            if change.entry_id and skill_group.id != change.entry_id:
                continue
            new_items = [s.strip() for s in change.after.split(",") if s.strip()]
            if new_items:
                skill_group.items = new_items
                return True
        return False

    return False


@router.get("", response_model=list[ResumeSummaryResponse])
async def list_resumes(
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> list[ResumeSummaryResponse]:
    user_id = str(current_user["_id"])
    cursor = db.resumes.find({"userId": user_id}).sort("updatedAt", DESCENDING)
    docs = await cursor.to_list(length=100)
    summaries: list[ResumeSummaryResponse] = []
    for doc in docs:
        target = doc.get("targetJob") or {}
        ats = doc.get("atsReport") or {}
        pending = [c for c in doc.get("pendingChanges", []) if c.get("status") == "pending"]
        summaries.append(
            ResumeSummaryResponse(
                id=str(doc["_id"]),
                title=doc["title"],
                template_id=doc.get("templateId", "classic_ats"),
                target_role=target.get("role", ""),
                target_company=target.get("company", ""),
                ats_score=ats.get("score") if ats else None,
                pending_changes_count=len(pending),
                created_at=doc["createdAt"],
                updated_at=doc["updatedAt"],
            )
        )
    return summaries


@router.post("", response_model=ResumeResponse, status_code=status.HTTP_201_CREATED)
async def create_resume(
    payload: ResumeCreateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> ResumeResponse:
    user_id = str(current_user["_id"])
    if payload.content is not None:
        content = payload.content
    elif payload.clone_from_master:
        master = await get_or_create_master_profile(db, current_user)
        content = ResumeContent.model_validate(
            {
                "personalInfo": master.get("personalInfo", {}),
                "summary": master.get("summary", ""),
                "experience": master.get("experience", []),
                "education": master.get("education", []),
                "projects": master.get("projects", []),
                "skills": master.get("skills", []),
                "certifications": master.get("certifications", []),
            }
        )
    else:
        content = ResumeContent()

    target_job = payload.target_job or TargetJob()
    now = datetime.now(UTC)
    doc: dict[str, Any] = {
        "userId": user_id,
        "title": payload.title.strip(),
        "templateId": payload.template_id,
        "targetJob": sanitize_mongo_payload(target_job.model_dump(by_alias=True)),
        "content": sanitize_mongo_payload(content.model_dump(by_alias=True)),
        "atsReport": None,
        "pendingChanges": [],
        "createdAt": now,
        "updatedAt": now,
    }
    res = await db.resumes.insert_one(doc)
    doc["_id"] = res.inserted_id
    return doc_to_resume_response(doc)


@router.get("/{resume_id}", response_model=ResumeResponse)
async def get_resume(
    resume_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> ResumeResponse:
    doc = await get_owned_resume_doc(db, resume_id, str(current_user["_id"]))
    return doc_to_resume_response(doc)


@router.put("/{resume_id}", response_model=ResumeResponse)
async def update_resume(
    resume_id: str,
    payload: ResumeUpdateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> ResumeResponse:
    user_id = str(current_user["_id"])
    doc = await get_owned_resume_doc(db, resume_id, user_id)

    updates: dict[str, Any] = {"updatedAt": datetime.now(UTC)}
    if payload.title is not None:
        updates["title"] = payload.title.strip()
    if payload.template_id is not None:
        updates["templateId"] = payload.template_id
    if payload.target_job is not None:
        updates["targetJob"] = sanitize_mongo_payload(payload.target_job.model_dump(by_alias=True))
    if payload.content is not None:
        updates["content"] = sanitize_mongo_payload(payload.content.model_dump(by_alias=True))

    await db.resumes.update_one({"_id": doc["_id"], "userId": user_id}, {"$set": updates})
    refreshed = await db.resumes.find_one({"_id": doc["_id"]})
    assert refreshed is not None
    return doc_to_resume_response(refreshed)


@router.delete("/{resume_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resume(
    resume_id: str,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> None:
    user_id = str(current_user["_id"])
    doc = await get_owned_resume_doc(db, resume_id, user_id)
    await db.resumes.delete_one({"_id": doc["_id"], "userId": user_id})


@router.post("/{resume_id}/changes/apply", response_model=ResumeResponse)
async def apply_changes(
    resume_id: str,
    payload: ApplyChangesRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> ResumeResponse:
    user_id = str(current_user["_id"])
    doc = await get_owned_resume_doc(db, resume_id, user_id)

    content = ResumeContent.model_validate(doc.get("content", {}))
    proposals = [ChangeProposal.model_validate(c) for c in doc.get("pendingChanges", [])]

    accept_set = set(payload.accept_ids)
    reject_set = set(payload.reject_ids)
    mutated = False

    for proposal in proposals:
        if proposal.status != "pending":
            continue
        if payload.accept_all or proposal.change_id in accept_set:
            if _apply_change_to_content(content, proposal):
                proposal.status = "accepted"
                mutated = True
        elif payload.reject_all or proposal.change_id in reject_set:
            proposal.status = "rejected"

    updates: dict[str, Any] = {
        "content": sanitize_mongo_payload(content.model_dump(by_alias=True)),
        "pendingChanges": [p.model_dump(by_alias=True) for p in proposals],
        "updatedAt": datetime.now(UTC),
    }

    if mutated:
        target_job = TargetJob.model_validate(doc.get("targetJob", {}))
        ats_report = compute_ats_report(
            content=content,
            jd_keywords=target_job.extracted_keywords,
            required_skills=target_job.required_skills,
        )
        updates["atsReport"] = ats_report.model_dump(by_alias=True)

    await db.resumes.update_one({"_id": doc["_id"], "userId": user_id}, {"$set": updates})
    refreshed = await db.resumes.find_one({"_id": doc["_id"]})
    assert refreshed is not None
    return doc_to_resume_response(refreshed)


@router.post("/{resume_id}/preview-html", response_class=HTMLResponse)
async def preview_resume_html(
    resume_id: str,
    template_id: TemplateId | None = Query(default=None, alias="templateId"),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> HTMLResponse:
    doc = await get_owned_resume_doc(db, resume_id, str(current_user["_id"]))
    content = ResumeContent.model_validate(doc.get("content", {}))
    selected_template: TemplateId = template_id or doc.get("templateId", "classic_ats")
    html = render_resume_html(content, selected_template)
    return HTMLResponse(content=html)


@router.post("/{resume_id}/export/pdf")
async def export_resume_pdf(
    resume_id: str,
    template_id: TemplateId | None = Query(default=None, alias="templateId"),
    current_user: dict[str, Any] = Depends(get_current_user),
    db: AsyncIOMotorDatabase[Any] = Depends(get_db),
) -> Response:
    doc = await get_owned_resume_doc(db, resume_id, str(current_user["_id"]))
    content = ResumeContent.model_validate(doc.get("content", {}))
    selected_template: TemplateId = template_id or doc.get("templateId", "classic_ats")
    pdf_bytes = await render_resume_pdf(content, selected_template)

    safe_title = re.sub(r"[^A-Za-z0-9_-]+", "_", doc.get("title", "resume")).strip("_") or "resume"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_title}.pdf"',
            "X-Template-Id": selected_template,
        },
    )
