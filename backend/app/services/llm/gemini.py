from __future__ import annotations

import asyncio
from typing import Any, TypeVar

from fastapi import HTTPException, status
from google import genai
from google.genai import types
from pydantic import BaseModel

from app.models.ai import (
    LLMBulletRewriteOutput,
    LLMExtractedJD,
    LLMParsedResumeOutput,
    LLMResumeAuditOutput,
)
from app.services.llm.base import (
    SYSTEM_SECURITY_PREAMBLE,
    LLMProvider,
    build_audit_and_rewrite_prompt,
    build_bullet_rewrite_prompt,
    build_jd_extraction_prompt,
    build_parse_resume_prompt,
)

TModel = TypeVar("TModel", bound=BaseModel)


class GeminiLLMProvider(LLMProvider):
    """Google Gemini provider enforcing structured Pydantic JSON outputs."""

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash") -> None:
        if not api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="GEMINI_API_KEY is not configured. Set GEMINI_API_KEY or switch LLM_PROVIDER=mock.",
            )
        self._client = genai.Client(api_key=api_key)
        self._model = model

    async def _generate_structured(self, prompt: str, response_model: type[TModel]) -> TModel:
        def _call() -> str:
            response = self._client.models.generate_content(
                model=self._model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=SYSTEM_SECURITY_PREAMBLE,
                    response_mime_type="application/json",
                    response_schema=response_model,
                    temperature=0.3,
                ),
            )
            if not response.text:
                raise RuntimeError("Empty response from Gemini API.")
            return response.text

        try:
            raw_json = await asyncio.to_thread(_call)
            return response_model.model_validate_json(raw_json)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Gemini structured generation failed: {exc}",
            ) from exc

    async def extract_jd(self, jd_text: str) -> LLMExtractedJD:
        return await self._generate_structured(build_jd_extraction_prompt(jd_text), LLMExtractedJD)

    async def enhance_bullet(
        self,
        bullet_text: str,
        role: str,
        company: str,
        target_jd: str,
        num_variants: int,
    ) -> LLMBulletRewriteOutput:
        prompt = build_bullet_rewrite_prompt(bullet_text, role, company, target_jd, num_variants)
        return await self._generate_structured(prompt, LLMBulletRewriteOutput)

    async def parse_resume_text(self, masked_text: str) -> LLMParsedResumeOutput:
        prompt = build_parse_resume_prompt(masked_text)
        return await self._generate_structured(prompt, LLMParsedResumeOutput)

    async def audit_and_rewrite_resume(
        self,
        resume_without_pii: dict[str, Any],
        target_jd: str | None,
        missing_keywords: list[str],
    ) -> LLMResumeAuditOutput:
        prompt = build_audit_and_rewrite_prompt(resume_without_pii, target_jd, missing_keywords)
        return await self._generate_structured(prompt, LLMResumeAuditOutput)
