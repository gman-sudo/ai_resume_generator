from __future__ import annotations

import json
from collections.abc import AsyncGenerator
from typing import Any

from app.core.sanitize import sanitize_prompt_input
from app.models.ai import EnhanceBulletResponse
from app.models.profile import ResumeContent
from app.models.resume import ATSReport, ChangeProposal, TargetJob
from app.services.ats_scorer import compute_ats_report, extract_keywords_deterministic
from app.services.llm import get_llm_provider
from app.services.pii_scrubber import restore_resume_content, scrub_pii


def _format_sse(event: str, data: dict[str, Any]) -> str:
    """Format a standard Server-Sent Event frame."""
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def parse_uploaded_resume_workflow(raw_text: str) -> tuple[ResumeContent, int]:
    """Scrub PII locally -> parse via LLM -> restore PII locally."""
    cleaned = sanitize_prompt_input(raw_text, max_chars=20000)
    scrub_result = scrub_pii(cleaned)
    provider = get_llm_provider()
    parsed = await provider.parse_resume_text(scrub_result.masked_text)
    restored = restore_resume_content(parsed.content, scrub_result)
    return restored, scrub_result.redacted_count


async def enhance_bullet_workflow(
    bullet_text: str,
    role: str,
    company: str,
    target_jd: str,
    num_variants: int,
) -> EnhanceBulletResponse:
    provider = get_llm_provider()
    # Scrub any accidental PII in free-text bullet before external LLM call
    scrub_result = scrub_pii(bullet_text)
    result = await provider.enhance_bullet(
        bullet_text=scrub_result.masked_text,
        role=sanitize_prompt_input(role, max_chars=160),
        company=sanitize_prompt_input(company, max_chars=160),
        target_jd=sanitize_prompt_input(target_jd, max_chars=6000),
        num_variants=num_variants,
    )
    return EnhanceBulletResponse(original=bullet_text, variants=result.variants)


async def tailor_resume_to_jd_workflow(
    content: ResumeContent,
    job_description: str,
    target_role: str = "",
    target_company: str = "",
) -> tuple[TargetJob, ATSReport, list[ChangeProposal]]:
    """Extract JD keywords, compute ATS report, and propose PII-safe diff improvements."""
    provider = get_llm_provider()
    clean_jd = sanitize_prompt_input(job_description, max_chars=15000)

    det_keywords, det_skills = extract_keywords_deterministic(clean_jd)
    llm_jd = await provider.extract_jd(clean_jd)

    # Merge deterministic + LLM keywords without duplicates
    merged_keywords: list[str] = []
    seen_kw: set[str] = set()
    for kw in [*llm_jd.keywords, *det_keywords]:
        if kw.strip() and kw.strip().lower() not in seen_kw:
            merged_keywords.append(kw.strip())
            seen_kw.add(kw.strip().lower())

    merged_skills: list[str] = []
    seen_sk: set[str] = set()
    for sk in [*llm_jd.required_skills, *det_skills]:
        if sk.strip() and sk.strip().lower() not in seen_sk:
            merged_skills.append(sk.strip())
            seen_sk.add(sk.strip().lower())

    target_job = TargetJob(
        role=target_role or llm_jd.role,
        company=target_company or llm_jd.company,
        raw_description=clean_jd,
        extracted_keywords=merged_keywords[:30],
        required_skills=merged_skills[:20],
    )

    ats_report = compute_ats_report(
        content=content,
        jd_keywords=target_job.extracted_keywords,
        required_skills=target_job.required_skills,
    )

    # Strictly strip personalInfo before calling LLM
    audit_output = await provider.audit_and_rewrite_resume(
        resume_without_pii=content.without_pii(),
        target_jd=clean_jd,
        missing_keywords=ats_report.missing_keywords,
    )

    proposals = [
        ChangeProposal(
            section=item.section,
            entry_id=item.entry_id,
            bullet_id=item.bullet_id,
            before=item.before,
            after=item.after,
            reason=item.reason,
            category=item.category,
            status="pending",
        )
        for item in audit_output.changes
        if item.before.strip() != item.after.strip()
    ]

    # Attach any LLM-level audit findings into ATS feedback
    if audit_output.audit_findings:
        ats_report = compute_ats_report(
            content=content,
            jd_keywords=target_job.extracted_keywords,
            required_skills=target_job.required_skills,
            extra_feedback=audit_output.audit_findings,
        )

    return target_job, ats_report, proposals


async def stream_auto_improve_workflow(
    resume_id: str,
    content: ResumeContent,
    target_jd: str | None,
    existing_keywords: list[str] | None = None,
    existing_skills: list[str] | None = None,
    on_complete_callback: Any | None = None,
) -> AsyncGenerator[str, None]:
    """Multi-step autonomous resume improvement pipeline emitting SSE frames."""
    yield _format_sse(
        "stage",
        {
            "stage": "scrubbing_pii",
            "progress": 15,
            "message": "Removing personal identifiers before AI analysis.",
        },
    )
    pii_free_payload = content.without_pii()

    yield _format_sse(
        "stage",
        {
            "stage": "analyzing_ats",
            "progress": 35,
            "message": "Evaluating ATS keyword alignment and section structure.",
        },
    )

    keywords = list(existing_keywords or [])
    skills = list(existing_skills or [])
    clean_jd = sanitize_prompt_input(target_jd, max_chars=15000) if target_jd else ""
    provider = get_llm_provider()

    if clean_jd:
        det_kw, det_sk = extract_keywords_deterministic(clean_jd)
        llm_jd = await provider.extract_jd(clean_jd)
        keywords = list(dict.fromkeys([*llm_jd.keywords, *det_kw, *keywords]))[:30]
        skills = list(dict.fromkeys([*llm_jd.required_skills, *det_sk, *skills]))[:20]

    ats_report = compute_ats_report(
        content=content,
        jd_keywords=keywords,
        required_skills=skills,
    )

    yield _format_sse(
        "ats_snapshot",
        {
            "atsReport": ats_report.model_dump(by_alias=True, mode="json"),
        },
    )

    yield _format_sse(
        "stage",
        {
            "stage": "auditing_and_rewriting",
            "progress": 65,
            "message": "Auditing weak phrasing, missing impact metrics, and generating rewrites.",
        },
    )

    audit_output = await provider.audit_and_rewrite_resume(
        resume_without_pii=pii_free_payload,
        target_jd=clean_jd or None,
        missing_keywords=ats_report.missing_keywords,
    )

    proposals: list[ChangeProposal] = []
    for item in audit_output.changes:
        if item.before.strip() == item.after.strip():
            continue
        proposal = ChangeProposal(
            section=item.section,
            entry_id=item.entry_id,
            bullet_id=item.bullet_id,
            before=item.before,
            after=item.after,
            reason=item.reason,
            category=item.category,
            status="pending",
        )
        proposals.append(proposal)
        yield _format_sse("change", proposal.model_dump(by_alias=True, mode="json"))

    final_ats = compute_ats_report(
        content=content,
        jd_keywords=keywords,
        required_skills=skills,
        extra_feedback=audit_output.audit_findings,
    )

    if on_complete_callback is not None:
        await on_complete_callback(final_ats, proposals, clean_jd, keywords, skills)

    yield _format_sse(
        "stage",
        {
            "stage": "finalizing",
            "progress": 95,
            "message": "Saved proposed changes for side-by-side review.",
        },
    )

    yield _format_sse(
        "complete",
        {
            "resumeId": resume_id,
            "progress": 100,
            "auditFindings": audit_output.audit_findings,
            "atsReport": final_ats.model_dump(by_alias=True, mode="json"),
            "pendingChanges": [p.model_dump(by_alias=True, mode="json") for p in proposals],
        },
    )
