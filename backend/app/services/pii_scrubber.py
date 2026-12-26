from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.models.profile import ResumeContent

# Order matters: match specific URLs before generic URLs, emails before plain text, phones carefully.
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_LINKEDIN_RE = re.compile(
    r"(?:https?://)?(?:www\.)?linkedin\.com/in/[A-Za-z0-9_-]+/?",
    re.IGNORECASE,
)
_GITHUB_RE = re.compile(
    r"(?:https?://)?(?:www\.)?github\.com/[A-Za-z0-9_-]+/?",
    re.IGNORECASE,
)
_URL_RE = re.compile(r"https?://[^\s<>\"'\)\]]+", re.IGNORECASE)
_PHONE_RE = re.compile(
    r"(?<!\d)(?:\+\d{1,3}[\s.-]?)?(?:\(\d{2,5}\)|\d{2,5})(?:[\s.-]?\d{3,5}){1,3}(?!\d)"
)
_STREET_ADDRESS_RE = re.compile(
    r"\b\d{1,5}\s+[A-Za-z0-9.\s]{2,40}\s+"
    r"(?:Street|St\.?|Avenue|Ave\.?|Road|Rd\.?|Boulevard|Blvd\.?|Lane|Ln\.?|Drive|Dr\.?|Court|Ct\.?|Way|Parkway|Pkwy\.?)"
    r"(?:,?\s*(?:Apt\.?|Suite|Ste\.?|Unit|#)\s*[A-Za-z0-9-]+)?\b",
    re.IGNORECASE,
)


@dataclass
class ScrubResult:
    masked_text: str
    mapping: dict[str, str] = field(default_factory=dict)
    extracted_pii: dict[str, str] = field(default_factory=dict)

    @property
    def redacted_count(self) -> int:
        return len(self.mapping)


def scrub_pii(text: str) -> ScrubResult:
    """Mask sensitive identifiers locally before raw resume text is sent to any external LLM."""
    mapping: dict[str, str] = {}
    extracted: dict[str, str] = {}
    counters: dict[str, int] = {}

    def _make_replacer(label: str, extract_key: str | None = None):
        def _replace(match: re.Match[str]) -> str:
            original = match.group(0).strip()
            # Avoid redacting short date ranges like "2022-2024" as phone numbers
            if label == "PHONE":
                digits = re.sub(r"\D", "", original)
                if len(digits) < 9 or len(digits) > 15:
                    return match.group(0)
                if re.fullmatch(r"(19|20)\d{2}\s*[-–]\s*(19|20)\d{2}", original):
                    return match.group(0)

            counters[label] = counters.get(label, 0) + 1
            placeholder = f"[{label}_{counters[label]}]"
            mapping[placeholder] = original
            if extract_key and extract_key not in extracted:
                extracted[extract_key] = original
            return placeholder

        return _replace

    masked = text
    masked = _EMAIL_RE.sub(_make_replacer("EMAIL", "email"), masked)
    masked = _LINKEDIN_RE.sub(_make_replacer("LINKEDIN", "linkedin"), masked)
    masked = _GITHUB_RE.sub(_make_replacer("GITHUB", "github"), masked)
    masked = _URL_RE.sub(_make_replacer("URL", "portfolio"), masked)
    masked = _STREET_ADDRESS_RE.sub(_make_replacer("ADDRESS", "location"), masked)
    masked = _PHONE_RE.sub(_make_replacer("PHONE", "phone"), masked)

    return ScrubResult(masked_text=masked, mapping=mapping, extracted_pii=extracted)


def restore_text(text: str, mapping: dict[str, str]) -> str:
    """Restore masked PII tokens back to original values locally."""
    restored = text
    for placeholder, original in mapping.items():
        restored = restored.replace(placeholder, original)
    return restored


def _restore_obj(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, str):
        return restore_text(value, mapping)
    if isinstance(value, list):
        return [_restore_obj(item, mapping) for item in value]
    if isinstance(value, dict):
        return {k: _restore_obj(v, mapping) for k, v in value.items()}
    return value


def restore_resume_content(content: ResumeContent, scrub_result: ScrubResult) -> ResumeContent:
    """Restore masked tokens across parsed ResumeContent and backfill extracted contact info."""
    raw = content.model_dump(by_alias=True)
    restored = _restore_obj(raw, scrub_result.mapping)

    personal = restored.setdefault("personalInfo", {})
    for field_name in ("email", "phone", "linkedin", "github", "portfolio", "location"):
        if not personal.get(field_name) and scrub_result.extracted_pii.get(field_name):
            personal[field_name] = scrub_result.extracted_pii[field_name]

    return ResumeContent.model_validate(restored)
