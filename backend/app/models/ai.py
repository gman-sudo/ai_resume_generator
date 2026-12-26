from __future__ import annotations

from typing import Literal

from pydantic import Field

from app.models.base import CamelModel
from app.models.profile import ResumeContent
from app.models.resume import ATSReport, ChangeCategory, ChangeProposal, ChangeSection, TargetJob


class EnhanceBulletRequest(CamelModel):
    bullet_text: str = Field(min_length=3, max_length=1000)
    role: str = Field(default="", max_length=160)
    company: str = Field(default="", max_length=160)
    target_job_description: str = Field(default="", max_length=10000)
    num_variants: int = Field(default=3, ge=1, le=5)


class BulletVariant(CamelModel):
    rewritten: str
    framework: Literal["STAR", "XYZ"] = "XYZ"
    rationale: str
    suggested_metrics: list[str] = Field(default_factory=list)


class EnhanceBulletResponse(CamelModel):
    original: str
    variants: list[BulletVariant]


class TailorJDRequest(CamelModel):
    resume_id: str
    job_description: str = Field(min_length=20, max_length=15000)
    target_role: str = Field(default="", max_length=160)
    target_company: str = Field(default="", max_length=160)


class TailorJDResponse(CamelModel):
    resume_id: str
    target_job: TargetJob
    ats_report: ATSReport
    pending_changes: list[ChangeProposal]


class ATSScoreRequest(CamelModel):
    resume_id: str
    job_description: str | None = Field(default=None, max_length=15000)
    include_ai_feedback: bool = False


class ATSScoreResponse(CamelModel):
    resume_id: str
    ats_report: ATSReport


class AutoImproveRequest(CamelModel):
    resume_id: str
    target_job_description: str | None = Field(default=None, max_length=15000)


# ---- Strict LLM Structured Output Models ----


class LLMExtractedJD(CamelModel):
    role: str = ""
    company: str = ""
    keywords: list[str] = Field(default_factory=list)
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)


class LLMBulletRewriteOutput(CamelModel):
    variants: list[BulletVariant] = Field(default_factory=list)


class LLMProposedChange(CamelModel):
    section: ChangeSection
    entry_id: str | None = None
    bullet_id: str | None = None
    before: str
    after: str
    reason: str
    category: ChangeCategory = "impact"


class LLMResumeAuditOutput(CamelModel):
    audit_findings: list[str] = Field(default_factory=list)
    changes: list[LLMProposedChange] = Field(default_factory=list)


class LLMParsedResumeOutput(CamelModel):
    content: ResumeContent
