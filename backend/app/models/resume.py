from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from pydantic import Field

from app.models.base import CamelModel, new_uuid
from app.models.profile import ResumeContent

TemplateId = Literal["classic_ats", "modern_minimal"]
ChangeSection = Literal["summary", "experience", "projects", "education", "skills"]
ChangeCategory = Literal["impact", "ats_keyword", "clarity", "quantification", "formatting"]
ChangeStatus = Literal["pending", "accepted", "rejected"]


class TargetJob(CamelModel):
    role: str = Field(default="", max_length=160)
    company: str = Field(default="", max_length=160)
    raw_description: str = Field(default="", max_length=15000)
    extracted_keywords: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)


class ATSReport(CamelModel):
    score: int = Field(ge=0, le=100)
    keyword_score: int = Field(ge=0, le=100)
    section_score: int = Field(ge=0, le=100)
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)
    section_feedback: list[str] = Field(default_factory=list)
    computed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ChangeProposal(CamelModel):
    """Structured before/after diff item consumed by react-diff-viewer on the frontend."""

    change_id: str = Field(default_factory=new_uuid)
    section: ChangeSection
    entry_id: str | None = None
    bullet_id: str | None = None
    before: str
    after: str
    reason: str = Field(max_length=500)
    category: ChangeCategory = "impact"
    status: ChangeStatus = "pending"


class ResumeCreateRequest(CamelModel):
    title: str = Field(default="Untitled Resume", min_length=1, max_length=160)
    template_id: TemplateId = "classic_ats"
    clone_from_master: bool = True
    target_job: TargetJob | None = None
    content: ResumeContent | None = None


class ResumeUpdateRequest(CamelModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    template_id: TemplateId | None = None
    target_job: TargetJob | None = None
    content: ResumeContent | None = None


class ResumeSummaryResponse(CamelModel):
    id: str
    title: str
    template_id: TemplateId
    target_role: str = ""
    target_company: str = ""
    ats_score: int | None = None
    pending_changes_count: int = 0
    created_at: datetime
    updated_at: datetime


class ResumeResponse(CamelModel):
    id: str
    user_id: str
    title: str
    template_id: TemplateId
    target_job: TargetJob = Field(default_factory=TargetJob)
    content: ResumeContent = Field(default_factory=ResumeContent)
    ats_report: ATSReport | None = None
    pending_changes: list[ChangeProposal] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ApplyChangesRequest(CamelModel):
    accept_ids: list[str] = Field(default_factory=list)
    reject_ids: list[str] = Field(default_factory=list)
    accept_all: bool = False
    reject_all: bool = False


class TemplateInfo(CamelModel):
    id: TemplateId
    name: str
    description: str
    ats_friendly: bool = True
    best_for: str
