from __future__ import annotations

import re
from datetime import UTC, datetime

from app.models.profile import ResumeContent
from app.models.resume import ATSReport

# Curated normalized catalog of high-signal technical & role keywords for deterministic extraction
KNOWN_SKILLS: list[str] = [
    "Python",
    "JavaScript",
    "TypeScript",
    "Java",
    "Go",
    "Rust",
    "C++",
    "C#",
    "SQL",
    "NoSQL",
    "FastAPI",
    "Django",
    "Flask",
    "Node.js",
    "Express",
    "NestJS",
    "React",
    "Next.js",
    "Vue",
    "Angular",
    "Tailwind CSS",
    "HTML",
    "CSS",
    "MongoDB",
    "PostgreSQL",
    "MySQL",
    "Redis",
    "Elasticsearch",
    "GraphQL",
    "REST API",
    "gRPC",
    "WebSockets",
    "Microservices",
    "Docker",
    "Kubernetes",
    "AWS",
    "GCP",
    "Azure",
    "Terraform",
    "CI/CD",
    "Git",
    "GitHub Actions",
    "Linux",
    "Nginx",
    "Kafka",
    "RabbitMQ",
    "Celery",
    "PyTorch",
    "TensorFlow",
    "LangChain",
    "LangGraph",
    "OpenAI",
    "Gemini",
    "LLM",
    "RAG",
    "Machine Learning",
    "Deep Learning",
    "Data Structures",
    "Algorithms",
    "System Design",
    "Agile",
    "Scrum",
    "JWT",
    "OAuth",
    "Pytest",
    "Jest",
    "Cypress",
    "Playwright",
    "WeasyPrint",
    "Puppeteer",
    "Pandas",
    "NumPy",
    "Spark",
    "Airflow",
]

STRONG_ACTION_VERBS = {
    "architected",
    "automated",
    "built",
    "created",
    "delivered",
    "designed",
    "developed",
    "engineered",
    "enhanced",
    "implemented",
    "improved",
    "increased",
    "launched",
    "led",
    "migrated",
    "optimized",
    "orchestrated",
    "reduced",
    "refactored",
    "scaled",
    "shipped",
    "spearheaded",
    "streamlined",
}

WEAK_PHRASES = (
    "worked on",
    "helped with",
    "responsible for",
    "assisted with",
    "duties included",
    "tasked with",
    "participated in",
)

_METRIC_RE = re.compile(r"(\d+(?:\.\d+)?%|\$\d+[\d,.]*[kmbKMB]?|\b\d+[\d,.]*\s*(?:x|ms|s|users|requests|req/s|rps|hours|days|months|engineers|clients|customers|tb|gb|mb|k|m)\b)", re.IGNORECASE)


def _contains_keyword(haystack_lower: str, keyword: str) -> bool:
    kw = keyword.strip().lower()
    if not kw:
        return False
    # Special handling for symbols like C++, C#, Node.js, CI/CD
    escaped = re.escape(kw)
    pattern = rf"(?<![a-z0-9]){escaped}(?![a-z0-9])"
    return re.search(pattern, haystack_lower) is not None


def extract_keywords_deterministic(job_description: str) -> tuple[list[str], list[str]]:
    """Deterministically extract technical skills and high-signal keywords from a job description."""
    if not job_description.strip():
        return [], []

    jd_lower = job_description.lower()
    matched_skills: list[str] = []
    for skill in KNOWN_SKILLS:
        if _contains_keyword(jd_lower, skill):
            matched_skills.append(skill)

    # Also catch explicit capitalized acronyms (e.g., HIPAA, SOC2, ETL, NLP, OCR, SSE)
    acronyms = re.findall(r"\b[A-Z]{2,6}\d?\b", job_description)
    stop_acronyms = {"THE", "AND", "FOR", "WITH", "YOU", "OUR", "ARE", "NOT", "ALL", "BUT", "HAS", "WHO"}
    keywords = list(matched_skills)
    seen = {k.lower() for k in keywords}
    for acr in acronyms:
        if acr not in stop_acronyms and acr.lower() not in seen:
            keywords.append(acr)
            seen.add(acr.lower())

    return keywords[:30], matched_skills[:20]


def flatten_resume_text(content: ResumeContent) -> str:
    """Flatten resume content (excluding PII) into searchable text for ATS evaluation."""
    parts: list[str] = []
    if content.summary:
        parts.append(content.summary)
    for exp in content.experience:
        parts.extend([exp.role, exp.company])
        parts.extend(b.text for b in exp.bullets)
    for proj in content.projects:
        parts.extend([proj.name, proj.role, " ".join(proj.tech_stack)])
        parts.extend(b.text for b in proj.bullets)
    for edu in content.education:
        parts.extend([edu.institution, edu.degree, edu.field])
        parts.extend(h.text for h in edu.highlights)
    for cat in content.skills:
        parts.append(cat.category)
        parts.extend(cat.items)
    for cert in content.certifications:
        parts.extend([cert.name, cert.issuer])
    return "\n".join(p for p in parts if p)


def compute_ats_report(
    content: ResumeContent,
    jd_keywords: list[str] | None = None,
    required_skills: list[str] | None = None,
    extra_feedback: list[str] | None = None,
) -> ATSReport:
    """Compute a transparent hybrid ATS score (keyword alignment + structural quality)."""
    resume_text = flatten_resume_text(content)
    resume_lower = resume_text.lower()

    # Deduplicate target keywords while preserving priority of required_skills
    required_set = {s.strip().lower() for s in (required_skills or []) if s.strip()}
    combined_keywords: list[str] = []
    seen: set[str] = set()
    for kw in [*(required_skills or []), *(jd_keywords or [])]:
        clean = kw.strip()
        if clean and clean.lower() not in seen:
            combined_keywords.append(clean)
            seen.add(clean.lower())

    matched: list[str] = []
    missing: list[str] = []
    weighted_earned = 0.0
    weighted_total = 0.0

    for kw in combined_keywords:
        weight = 2.0 if kw.lower() in required_set else 1.0
        weighted_total += weight
        if _contains_keyword(resume_lower, kw):
            matched.append(kw)
            weighted_earned += weight
        else:
            missing.append(kw)

    keyword_score = round((weighted_earned / weighted_total) * 100) if weighted_total > 0 else 0

    # Structural & writing quality rubric (0..100)
    section_score = 0
    feedback: list[str] = []

    if content.summary and len(content.summary.split()) >= 15:
        section_score += 15
    else:
        feedback.append("Add a concise 2–3 line professional summary tailored to your target role.")

    all_bullets = [
        b.text.strip()
        for exp in content.experience
        for b in exp.bullets
        if b.text.strip()
    ] + [
        b.text.strip()
        for proj in content.projects
        for b in proj.bullets
        if b.text.strip()
    ]

    if content.experience or content.projects:
        section_score += 20
    else:
        feedback.append("Add work experience or projects with concrete achievement bullet points.")

    if content.education:
        section_score += 10
    else:
        feedback.append("Include an Education section for complete ATS parsing.")

    total_skills = sum(len(cat.items) for cat in content.skills)
    if total_skills >= 5:
        section_score += 15
    else:
        feedback.append("List at least 5 relevant technical and domain skills grouped by category.")

    if all_bullets:
        quantified = sum(1 for b in all_bullets if _METRIC_RE.search(b))
        quant_ratio = quantified / len(all_bullets)
        section_score += round(20 * min(1.0, quant_ratio / 0.5))
        if quant_ratio < 0.4:
            feedback.append(
                f"Only {quantified}/{len(all_bullets)} bullet points include measurable impact metrics (%, latency, users, revenue)."
            )

        strong_starts = sum(
            1
            for b in all_bullets
            if b.split()[0].lower().strip(".,;:") in STRONG_ACTION_VERBS
        )
        weak_hits = sum(
            1 for b in all_bullets if any(phrase in b.lower() for phrase in WEAK_PHRASES)
        )
        verb_score = round(20 * min(1.0, strong_starts / max(1, len(all_bullets) * 0.6)))
        verb_score = max(0, verb_score - weak_hits * 4)
        section_score += verb_score
        if weak_hits > 0:
            feedback.append(
                f"Detected {weak_hits} bullet(s) using passive phrasing (e.g., 'Worked on', 'Responsible for'). Replace with strong action verbs."
            )
    else:
        feedback.append("Add impact-driven bullet points under your experience or project entries.")

    if missing:
        top_missing = ", ".join(missing[:6])
        feedback.append(f"Consider naturally incorporating missing target keywords: {top_missing}.")

    if extra_feedback:
        for item in extra_feedback:
            if item and item not in feedback:
                feedback.append(item)

    section_score = max(0, min(100, section_score))
    overall_score = (
        round(0.65 * keyword_score + 0.35 * section_score)
        if weighted_total > 0
        else section_score
    )

    return ATSReport(
        score=max(0, min(100, overall_score)),
        keyword_score=keyword_score,
        section_score=section_score,
        matched_keywords=matched,
        missing_keywords=missing,
        section_feedback=feedback,
        computed_at=datetime.now(UTC),
    )
