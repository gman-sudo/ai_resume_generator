from __future__ import annotations

import pymupdf
import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register_user


@pytest.mark.asyncio
async def test_templates_html_preview_and_ats_readable_pdf_export(client: AsyncClient) -> None:
    # Public templates endpoint
    tpl_res = await client.get("/api/v1/templates")
    assert tpl_res.status_code == 200
    template_ids = [t["id"] for t in tpl_res.json()]
    assert "classic_ats" in template_ids
    assert "modern_minimal" in template_ids

    auth = await register_user(client, email="pdfuser@example.com", full_name="Gagan PDF")
    headers = auth_headers(auth["accessToken"])

    created = await client.post(
        "/api/v1/resumes",
        json={
            "title": "Senior Backend Resume",
            "templateId": "classic_ats",
            "cloneFromMaster": False,
            "content": {
                "personalInfo": {
                    "fullName": "Gagan PDF",
                    "email": "pdfuser@example.com",
                    "phone": "+91 98765 00000",
                    "location": "Bengaluru, India",
                    "github": "github.com/gman-sudo",
                },
                "summary": "Backend engineer specializing in FastAPI, MongoDB, and <script>alert(1)</script>.",
                "experience": [
                    {
                        "id": "exp-1",
                        "company": "FinScale",
                        "role": "Backend Engineer",
                        "location": "Remote",
                        "startDate": "2024",
                        "endDate": "Present",
                        "current": True,
                        "bullets": [
                            {
                                "id": "b-1",
                                "text": "Architected FastAPI microservices cutting p95 latency by 42%.",
                            }
                        ],
                    }
                ],
                "skills": [
                    {"id": "sk-1", "category": "Languages", "items": ["Python", "TypeScript", "SQL"]}
                ],
            },
        },
        headers=headers,
    )
    assert created.status_code == 201
    resume_id = created.json()["id"]

    # HTML Preview must escape unsafe HTML tags (XSS protection)
    html_res = await client.post(
        f"/api/v1/resumes/{resume_id}/preview-html",
        headers=headers,
    )
    assert html_res.status_code == 200
    assert "Gagan PDF" in html_res.text
    assert "<script>alert(1)</script>" not in html_res.text
    assert "&lt;script&gt;" in html_res.text

    # Export both templates to PDF and verify selectable ATS text via PyMuPDF
    for tpl in ("classic_ats", "modern_minimal"):
        pdf_res = await client.post(
            f"/api/v1/resumes/{resume_id}/export/pdf?templateId={tpl}",
            headers=headers,
        )
        assert pdf_res.status_code == 200, pdf_res.text
        assert pdf_res.headers["content-type"] == "application/pdf"
        assert pdf_res.content.startswith(b"%PDF-")

        with pymupdf.open(stream=pdf_res.content, filetype="pdf") as pdf_doc:
            assert pdf_doc.page_count >= 1
            extracted = "\n".join(page.get_text("text") for page in pdf_doc)

        assert "gagan pdf" in extracted.lower()
        assert "pdfuser@example.com" in extracted
        assert "Architected FastAPI microservices cutting p95 latency by 42%." in extracted
