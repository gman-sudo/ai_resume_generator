from __future__ import annotations

import io

import pymupdf
import pytest
from docx import Document
from httpx import AsyncClient

from tests.conftest import auth_headers, register_user


def _build_sample_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    text = (
        "Gagan Kumar\n"
        "gagan.resume@example.com | +1 (555) 234-5678\n"
        "https://github.com/gman-sudo | https://linkedin.com/in/gagankumar\n\n"
        "Summary\n"
        "Backend developer experienced in Python, FastAPI, MongoDB, and Docker.\n\n"
        "Experience\n"
        "- Worked on backend REST APIs for resume processing\n"
        "- Helped with MongoDB database indexing and authentication\n\n"
        "Education\n"
        "State University of Technology\n"
    )
    page.insert_text((50, 50), text)
    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


def _build_sample_docx_bytes() -> bytes:
    doc = Document()
    doc.add_paragraph("Priya Nair")
    doc.add_paragraph("priya.nair@example.com | +91 98765 11223")
    doc.add_paragraph("Summary")
    doc.add_paragraph("Full-stack engineer building React and Python FastAPI applications.")
    doc.add_paragraph("Experience")
    doc.add_paragraph("- Built microservices with FastAPI, Redis, and AWS")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_upload_pdf_and_docx_parses_and_restores_pii(client: AsyncClient) -> None:
    auth = await register_user(client, email="uploader@example.com")
    headers = auth_headers(auth["accessToken"])

    # Valid PDF upload with save=true
    pdf_res = await client.post(
        "/api/v1/profile/upload?save=true",
        files={"file": ("my_resume.pdf", _build_sample_pdf_bytes(), "application/pdf")},
        headers=headers,
    )
    assert pdf_res.status_code == 200, pdf_res.text
    body = pdf_res.json()
    assert body["saved"] is True
    assert body["piiRedactedCount"] >= 3
    personal = body["parsedProfile"]["personalInfo"]
    assert personal["email"] == "gagan.resume@example.com"
    assert "555" in personal["phone"]
    assert "github.com/gman-sudo" in personal["github"]

    # Confirm saved master profile reflects uploaded content & sourceFiles
    profile = await client.get("/api/v1/profile", headers=headers)
    assert profile.status_code == 200
    assert profile.json()["personalInfo"]["email"] == "gagan.resume@example.com"
    assert len(profile.json()["sourceFiles"]) == 1

    # Valid DOCX upload (preview only, save=false)
    docx_res = await client.post(
        "/api/v1/profile/upload?save=false",
        files={
            "file": (
                "priya.docx",
                _build_sample_docx_bytes(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        headers=headers,
    )
    assert docx_res.status_code == 200, docx_res.text
    assert docx_res.json()["parsedProfile"]["personalInfo"]["email"] == "priya.nair@example.com"
    assert docx_res.json()["saved"] is False


@pytest.mark.asyncio
async def test_upload_rejects_invalid_types_and_fake_signatures(client: AsyncClient) -> None:
    auth = await register_user(client, email="badupload@example.com")
    headers = auth_headers(auth["accessToken"])

    # Disallowed extension
    txt_res = await client.post(
        "/api/v1/profile/upload",
        files={"file": ("notes.txt", b"hello world", "text/plain")},
        headers=headers,
    )
    assert txt_res.status_code == 400

    # Spoofed PDF extension with invalid magic bytes
    fake_pdf = await client.post(
        "/api/v1/profile/upload",
        files={"file": ("evil.pdf", b"not-a-real-pdf-header", "application/pdf")},
        headers=headers,
    )
    assert fake_pdf.status_code == 400
