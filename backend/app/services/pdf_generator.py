from __future__ import annotations

import asyncio
from pathlib import Path

from fastapi import HTTPException, status
from jinja2 import Environment, FileSystemLoader, select_autoescape
from weasyprint import HTML

from app.models.profile import ResumeContent
from app.models.resume import TemplateId, TemplateInfo

_TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "pdf"

_jinja_env = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)

AVAILABLE_TEMPLATES: dict[TemplateId, TemplateInfo] = {
    "classic_ats": TemplateInfo(
        id="classic_ats",
        name="Classic ATS",
        description="Traditional single-column serif/sans executive layout engineered for maximum ATS parse accuracy.",
        ats_friendly=True,
        best_for="Software Engineering, Finance, Consulting, and Enterprise roles",
    ),
    "modern_minimal": TemplateInfo(
        id="modern_minimal",
        name="Modern Minimal",
        description="Clean contemporary single-column layout with subtle accent typography and high scannability.",
        ats_friendly=True,
        best_for="Startups, Product, Full-Stack, and AI/ML roles",
    ),
}

_TEMPLATE_FILES: dict[TemplateId, str] = {
    "classic_ats": "classic_ats.html",
    "modern_minimal": "modern_minimal.html",
}


def list_templates() -> list[TemplateInfo]:
    return list(AVAILABLE_TEMPLATES.values())


def render_resume_html(content: ResumeContent, template_id: TemplateId) -> str:
    template_file = _TEMPLATE_FILES.get(template_id)
    if not template_file:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown templateId: {template_id}",
        )
    template = _jinja_env.get_template(template_file)
    return template.render(resume=content)


async def render_resume_pdf(content: ResumeContent, template_id: TemplateId) -> bytes:
    """Render HTML template to print-ready, selectable-text ATS PDF via WeasyPrint."""
    html_str = render_resume_html(content, template_id)

    def _compile() -> bytes:
        return HTML(string=html_str).write_pdf()

    return await asyncio.to_thread(_compile)
