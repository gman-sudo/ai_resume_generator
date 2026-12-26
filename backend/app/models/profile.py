from __future__ import annotations

from datetime import UTC, datetime

from pydantic import Field

from app.models.base import CamelModel, new_uuid


class BulletItem(CamelModel):
    id: str = Field(default_factory=new_uuid)
    text: str = Field(default="", max_length=1000)


class PersonalInfo(CamelModel):
    full_name: str = Field(default="", max_length=120)
    email: str = Field(default="", max_length=254)
    phone: str = Field(default="", max_length=40)
    location: str = Field(default="", max_length=120)
    linkedin: str = Field(default="", max_length=255)
    github: str = Field(default="", max_length=255)
    portfolio: str = Field(default="", max_length=255)


class ExperienceItem(CamelModel):
    id: str = Field(default_factory=new_uuid)
    company: str = Field(default="", max_length=160)
    role: str = Field(default="", max_length=160)
    location: str = Field(default="", max_length=120)
    start_date: str = Field(default="", max_length=40)
    end_date: str = Field(default="", max_length=40)
    current: bool = False
    bullets: list[BulletItem] = Field(default_factory=list, max_length=25)


class EducationItem(CamelModel):
    id: str = Field(default_factory=new_uuid)
    institution: str = Field(default="", max_length=200)
    degree: str = Field(default="", max_length=160)
    field: str = Field(default="", max_length=160)
    location: str = Field(default="", max_length=120)
    start_date: str = Field(default="", max_length=40)
    end_date: str = Field(default="", max_length=40)
    gpa: str = Field(default="", max_length=32)
    highlights: list[BulletItem] = Field(default_factory=list, max_length=15)


class ProjectItem(CamelModel):
    id: str = Field(default_factory=new_uuid)
    name: str = Field(default="", max_length=160)
    role: str = Field(default="", max_length=120)
    url: str = Field(default="", max_length=255)
    tech_stack: list[str] = Field(default_factory=list, max_length=30)
    start_date: str = Field(default="", max_length=40)
    end_date: str = Field(default="", max_length=40)
    bullets: list[BulletItem] = Field(default_factory=list, max_length=20)


class SkillCategory(CamelModel):
    id: str = Field(default_factory=new_uuid)
    category: str = Field(default="Skills", max_length=80)
    items: list[str] = Field(default_factory=list, max_length=60)


class CertificationItem(CamelModel):
    id: str = Field(default_factory=new_uuid)
    name: str = Field(default="", max_length=200)
    issuer: str = Field(default="", max_length=160)
    date: str = Field(default="", max_length=40)
    url: str = Field(default="", max_length=255)


class SourceFileRecord(CamelModel):
    file_id: str = Field(default_factory=new_uuid)
    filename: str
    storage_key: str
    content_type: str
    size_bytes: int
    uploaded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ResumeContent(CamelModel):
    """Canonical structured resume content shared between MasterProfile and TailoredResume."""

    personal_info: PersonalInfo = Field(default_factory=PersonalInfo)
    summary: str = Field(default="", max_length=2500)
    experience: list[ExperienceItem] = Field(default_factory=list, max_length=30)
    education: list[EducationItem] = Field(default_factory=list, max_length=15)
    projects: list[ProjectItem] = Field(default_factory=list, max_length=25)
    skills: list[SkillCategory] = Field(default_factory=list, max_length=20)
    certifications: list[CertificationItem] = Field(default_factory=list, max_length=25)

    def without_pii(self) -> dict:
        """Return a dict copy strictly omitting personalInfo before sending to any external LLM."""
        data = self.model_dump(by_alias=True)
        data.pop("personalInfo", None)
        return data


class MasterProfileUpdate(ResumeContent):
    """Payload to replace/update the authenticated user's master profile."""


class MasterProfileResponse(ResumeContent):
    id: str
    user_id: str
    source_files: list[SourceFileRecord] = Field(default_factory=list)
    updated_at: datetime


class ParsedUploadResponse(CamelModel):
    parsed_profile: ResumeContent
    saved: bool
    source_file: SourceFileRecord
    pii_redacted_count: int = Field(
        description="Number of PII entities masked locally before sending raw text to the LLM."
    )
