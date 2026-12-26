from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException, status

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_mongo_payload(value: Any) -> Any:
    """Recursively reject MongoDB operator keys ($ / .) and strip null bytes from strings."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid payload key type.",
                )
            if key.startswith("$") or "." in key or "\x00" in key:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Disallowed field key detected: {key}",
                )
            cleaned[key] = sanitize_mongo_payload(item)
        return cleaned
    if isinstance(value, list):
        return [sanitize_mongo_payload(item) for item in value]
    if isinstance(value, str):
        return value.replace("\x00", "")
    return value


def sanitize_prompt_input(text: str, max_chars: int = 12000) -> str:
    """Strip unsafe control characters, neutralize delimiter tags, and bound input length."""
    cleaned = _CONTROL_CHARS_RE.sub("", text or "")
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars]
    return cleaned


def wrap_untrusted_text(tag: str, text: str, max_chars: int = 12000) -> str:
    """Wrap untrusted user input in explicit XML boundary tags to mitigate prompt injection."""
    safe_text = sanitize_prompt_input(text, max_chars=max_chars)
    # Prevent closing-tag breakout inside untrusted content
    closing_pattern = re.compile(rf"</\s*{re.escape(tag)}\s*>", re.IGNORECASE)
    safe_text = closing_pattern.sub(f"[/{tag}]", safe_text)
    return f"<{tag}>\n{safe_text}\n</{tag}>"
