from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict
from pydantic.alias_generators import to_camel


def new_uuid() -> str:
    """Generate a stable UUID4 string for section entries and bullet points."""
    return str(uuid.uuid4())


class CamelModel(BaseModel):
    """Base Pydantic model with camelCase JSON aliases for frontend/MongoDB parity."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        str_strip_whitespace=True,
        from_attributes=True,
    )
