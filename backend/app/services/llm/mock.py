from __future__ import annotations

import re
from typing import Any

from app.models.ai import (
    BulletVariant,
    LLMBulletRewriteOutput,
    LLMExtractedJD,
    LLMParsedResumeOutput,
    LLMProposedChange,
    LLMResumeAuditOutput,
)
from app.models.profile import (
    BulletItem,
    EducationItem,
    ExperienceItem,
    PersonalInfo,
    ProjectItem,
    ResumeContent,
    SkillCategory,
)
from app.services.ats_scorer import WEAK_PHRASES, extract_keywords_deterministic
from app.services.llm.base import LLMProvider

_WEAK_PREFIX_RE = re.compile(
    r"^(?:worked on|helped with|helped build|responsible for|assisted with|assisted in|did|made)\s+",
    re.IGNORECASE,
)


def _upgrade_bullet(text: str, keyword_hint: str | None = None) -> str:
    cleaned = text.strip().rstrip(".")
    core = _WEAK_PREFIX_RE.sub("", cleaned)
    if core and core[0].isupper() and not core.startswith(("API", "SQL", "AWS", "GCP", "AI", "ML")):
        core = core[0].lower() + core[1:]
    suffix = f" leveraging {keyword_hint}" if keyword_hint else ""
    if any(ch.isdigit() for ch in cleaned):
        return f"Engineered {core}{suffix}, improving system reliability and delivery speed."
    return f"Engineered {core}{suffix}, reducing latency by [X%] and supporting [N] active users."


class MockLLMProvider(LLMProvider):
    """Deterministic offline LLM provider for zero-cost frontend dev and automated tests."""

    async def extract_jd(self, jd_text: str) -> LLMExtractedJD:
        keywords, skills = extract_keywords_deterministic(jd_text)
        role_match = re.search(
            r"(?:role|title|position|hiring(?:\s+a|\s+an)?)\s*[:\-]?\s*([A-Za-z0-9 /+-]{3,60})",
            jd_text,
            re.IGNORECASE,
        )
        company_match = re.search(
            r"(?:company|at|join)\s*[:\-]?\s*([A-Z][A-Za-z0-9&., ]{2,40})",
            jd_text,
        )
        return LLMExtractedJD(
            role=role_match.group(1).strip() if role_match else "Software Engineer",
            company=company_match.group(1).strip() if company_match else "",
            keywords=keywords or ["Backend", "REST API", "Testing"],
            required_skills=skills[:10] or ["Python", "REST API"],
            preferred_skills=skills[10:15],
        )

    async def enhance_bullet(
        self,
        bullet_text: str,
        role: str,
        company: str,
        target_jd: str,
        num_variants: int,
    ) -> LLMBulletRewriteOutput:
        _, jd_skills = extract_keywords_deterministic(target_jd) if target_jd else ([], [])
        hint = jd_skills[0] if jd_skills else None
        cleaned = _WEAK_PREFIX_RE.sub("", bullet_text.strip().rstrip("."))
        role_ctx = f" as {role}" if role else ""

        candidates = [
            BulletVariant(
                rewritten=f"Architected and shipped {cleaned}"
                + (f" using {hint}" if hint else "")
                + ", cutting p95 latency by [X%] across [N] daily requests.",
                framework="XYZ",
                rationale="Leads with strong engineering ownership and pairs concrete output with measurable latency/scale metrics.",
                suggested_metrics=["p95 latency reduction (%)", "daily request volume (N)"],
            ),
            BulletVariant(
                rewritten=f"Spearheaded {cleaned}{role_ctx} to resolve scalability bottlenecks, "
                "improving throughput by [X%] and saving [N] engineering hours/week.",
                framework="STAR",
                rationale="Frames the problem, technical action, and measurable business impact using STAR structure.",
                suggested_metrics=["throughput gain (%)", "engineering hours saved/week"],
            ),
            BulletVariant(
                rewritten=f"Delivered {cleaned} with automated test coverage ([X%]), "
                "reducing production defects by [Y%] over [N] releases.",
                framework="XYZ",
                rationale="Highlights engineering rigor, reliability, and sustained operational impact.",
                suggested_metrics=["test coverage (%)", "defect reduction (%)"],
            ),
            BulletVariant(
                rewritten=f"Streamlined {cleaned} in collaboration with cross-functional teams, "
                "accelerating release cadence by [X%].",
                framework="STAR",
                rationale="Emphasizes cross-team execution and delivery velocity.",
                suggested_metrics=["release cadence improvement (%)"],
            ),
            BulletVariant(
                rewritten=f"Optimized {cleaned} to lower infrastructure overhead by [$X/month] "
                "while maintaining [99.9%] uptime.",
                framework="XYZ",
                rationale="Connects technical improvements directly to cost efficiency and reliability.",
                suggested_metrics=["monthly cost savings ($)", "uptime SLA (%)"],
            ),
        ]
        return LLMBulletRewriteOutput(variants=candidates[:num_variants])

    async def parse_resume_text(self, masked_text: str) -> LLMParsedResumeOutput:
        lines = [line.strip() for line in masked_text.splitlines() if line.strip()]
        full_name = ""
        if lines and not lines[0].startswith("[") and len(lines[0].split()) <= 5:
            full_name = lines[0]

        def _find_token(prefix: str) -> str:
            m = re.search(rf"\[{prefix}_\d+\]", masked_text)
            return m.group(0) if m else ""

        personal = PersonalInfo(
            full_name=full_name,
            email=_find_token("EMAIL"),
            phone=_find_token("PHONE"),
            linkedin=_find_token("LINKEDIN"),
            github=_find_token("GITHUB"),
            portfolio=_find_token("URL"),
            location=_find_token("ADDRESS"),
        )

        # Heuristic section splitting so uploaded PDFs/DOCXs parse cleanly in mock mode
        bullets: list[BulletItem] = []
        summary_lines: list[str] = []
        edu_items: list[EducationItem] = []
        proj_items: list[ProjectItem] = []
        current_section = "header"

        for line in lines[1:]:
            lower = line.lower().strip(":")
            if lower in {"summary", "professional summary", "profile", "objective"}:
                current_section = "summary"
                continue
            if lower in {"experience", "work experience", "employment"}:
                current_section = "experience"
                continue
            if lower in {"education", "academics"}:
                current_section = "education"
                continue
            if lower in {"projects", "selected projects"}:
                current_section = "projects"
                continue
            if lower in {"skills", "technical skills"}:
                current_section = "skills"
                continue

            cleaned_bullet = line.lstrip("•-*–— ").strip()
            if current_section == "summary":
                summary_lines.append(line)
            elif current_section == "experience":
                bullets.append(BulletItem(text=cleaned_bullet))
            elif current_section == "education":
                if not edu_items:
                    edu_items.append(EducationItem(institution=line, degree="Bachelor of Science"))
                else:
                    edu_items[0].highlights.append(BulletItem(text=cleaned_bullet))
            elif current_section == "projects":
                if not proj_items:
                    proj_items.append(ProjectItem(name=cleaned_bullet[:80], bullets=[]))
                else:
                    proj_items[0].bullets.append(BulletItem(text=cleaned_bullet))
            elif line.startswith(("•", "-", "*")):
                bullets.append(BulletItem(text=cleaned_bullet))

        _, detected_skills = extract_keywords_deterministic(masked_text)
        experiences: list[ExperienceItem] = []
        if bullets:
            experiences.append(
                ExperienceItem(
                    company="Imported Experience",
                    role="Software Engineer",
                    bullets=bullets[:10],
                )
            )

        skills = (
            [SkillCategory(category="Technical Skills", items=detected_skills)]
            if detected_skills
            else []
        )

        content = ResumeContent(
            personal_info=personal,
            summary=" ".join(summary_lines)[:600],
            experience=experiences,
            education=edu_items,
            projects=proj_items,
            skills=skills,
        )
        return LLMParsedResumeOutput(content=content)

    async def audit_and_rewrite_resume(
        self,
        resume_without_pii: dict[str, Any],
        target_jd: str | None,
        missing_keywords: list[str],
    ) -> LLMResumeAuditOutput:
        findings: list[str] = []
        changes: list[LLMProposedChange] = []

        summary = (resume_without_pii.get("summary") or "").strip()
        top_missing = missing_keywords[:3]
        if not summary or len(summary.split()) < 18:
            kw_clause = (
                f" with hands-on focus in {', '.join(top_missing)}" if top_missing else ""
            )
            changes.append(
                LLMProposedChange(
                    section="summary",
                    entry_id=None,
                    bullet_id=None,
                    before=summary,
                    after=(
                        f"Results-driven software engineer specializing in scalable backend services, "
                        f"clean API design, and reliable production systems{kw_clause}."
                    ),
                    reason="Expanded summary to clearly communicate role fit and target keywords for ATS.",
                    category="ats_keyword" if top_missing else "clarity",
                )
            )
            findings.append("Professional summary is brief or missing target domain positioning.")

        keyword_idx = 0
        for exp in resume_without_pii.get("experience", []):
            entry_id = exp.get("id")
            for bullet in exp.get("bullets", []):
                text = (bullet.get("text") or "").strip()
                bullet_id = bullet.get("id")
                if not text:
                    continue
                is_weak = any(p in text.lower() for p in WEAK_PHRASES) or len(text.split()) < 8
                has_metric = any(ch.isdigit() for ch in text)
                if is_weak or not has_metric or keyword_idx < len(top_missing):
                    hint = top_missing[keyword_idx] if keyword_idx < len(top_missing) else None
                    if hint:
                        keyword_idx += 1
                    rewritten = _upgrade_bullet(text, keyword_hint=hint)
                    if rewritten != text:
                        changes.append(
                            LLMProposedChange(
                                section="experience",
                                entry_id=entry_id,
                                bullet_id=bullet_id,
                                before=text,
                                after=rewritten,
                                reason=(
                                    f"Replaced passive phrasing and aligned with target keyword '{hint}'."
                                    if hint
                                    else "Converted to action-oriented XYZ format with quantifiable impact placeholders."
                                ),
                                category="ats_keyword" if hint else "quantification",
                            )
                        )

        for proj in resume_without_pii.get("projects", []):
            entry_id = proj.get("id")
            for bullet in proj.get("bullets", []):
                text = (bullet.get("text") or "").strip()
                bullet_id = bullet.get("id")
                if not text:
                    continue
                if not any(ch.isdigit() for ch in text) or any(p in text.lower() for p in WEAK_PHRASES):
                    rewritten = _upgrade_bullet(text)
                    changes.append(
                        LLMProposedChange(
                            section="projects",
                            entry_id=entry_id,
                            bullet_id=bullet_id,
                            before=text,
                            after=rewritten,
                            reason="Strengthened action verb and added impact metric placeholders.",
                            category="impact",
                        )
                    )

        if not findings:
            findings.append("Audited all resume sections for action verbs, metrics, and ATS alignment.")

        return LLMResumeAuditOutput(audit_findings=findings, changes=changes)
