from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import ai, auth, profile, resumes
from app.models.resume import TemplateInfo
from app.services.pdf_generator import list_templates

api_router = APIRouter()
api_router.include_router(auth.router)
api_router.include_router(profile.router)
api_router.include_router(resumes.router)
api_router.include_router(ai.router)


@api_router.get("/templates", response_model=list[TemplateInfo], tags=["Templates"])
async def get_templates() -> list[TemplateInfo]:
    """Return all available ATS-friendly PDF templates."""
    return list_templates()
