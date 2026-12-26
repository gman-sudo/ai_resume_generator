from __future__ import annotations

import json

import pytest
from httpx import AsyncClient

from tests.conftest import auth_headers, register_user
from tests.test_profile_upload_and_parsing import _build_sample_pdf_bytes


def _parse_sse_frames(raw_body: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for chunk in raw_body.strip().split("\n\n"):
        event_name = ""
        data_line = ""
        for line in chunk.splitlines():
            if line.startswith("event:"):
                event_name = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                data_line = line.split(":", 1)[1].strip()
        if event_name and data_line:
            events.append((event_name, json.loads(data_line)))
    return events


@pytest.mark.asyncio
async def test_bullet_enhance_jd_tailoring_and_diff_approval(client: AsyncClient) -> None:
    auth = await register_user(client, email="aiuser@example.com", full_name="Gagan Engineer")
    headers = auth_headers(auth["accessToken"])

    # 1. Populate master profile
    profile_payload = {
        "personalInfo": {
            "fullName": "Gagan Engineer",
            "email": "aiuser@example.com",
            "phone": "+91 90000 12345",
            "location": "Bengaluru, India",
        },
        "summary": "Backend developer.",
        "experience": [
            {
                "id": "exp-1",
                "company": "Acme Tech",
                "role": "Backend Intern",
                "startDate": "Jan 2025",
                "endDate": "Present",
                "current": True,
                "bullets": [
                    {"id": "b-1", "text": "Worked on backend APIs for user login"},
                    {"id": "b-2", "text": "Helped with MongoDB queries"},
                ],
            }
        ],
        "education": [
            {
                "id": "edu-1",
                "institution": "NIT Bengaluru",
                "degree": "B.Tech",
                "field": "Computer Science",
                "startDate": "2021",
                "endDate": "2025",
            }
        ],
        "skills": [{"id": "sk-1", "category": "Backend", "items": ["Python", "MongoDB"]}],
    }
    put_res = await client.put("/api/v1/profile", json=profile_payload, headers=headers)
    assert put_res.status_code == 200

    # 2. Enhance a single weak bullet
    enh_res = await client.post(
        "/api/v1/ai/enhance-bullet",
        json={
            "bulletText": "Worked on backend APIs",
            "role": "Backend Intern",
            "company": "Acme Tech",
            "targetJobDescription": "Looking for FastAPI and Docker experience.",
            "numVariants": 3,
        },
        headers=headers,
    )
    assert enh_res.status_code == 200
    variants = enh_res.json()["variants"]
    assert len(variants) == 3
    assert all(v["framework"] in {"STAR", "XYZ"} for v in variants)

    # 3. Create tailored resume cloned from master profile
    create_res = await client.post(
        "/api/v1/resumes",
        json={"title": "FastAPI Backend Role", "templateId": "modern_minimal", "cloneFromMaster": True},
        headers=headers,
    )
    assert create_res.status_code == 201
    resume_id = create_res.json()["id"]

    # 4. Tailor to JD
    jd = (
        "Role: Backend Software Engineer\n"
        "We are hiring an engineer skilled in Python, FastAPI, MongoDB, Docker, Redis, and CI/CD "
        "to design high-throughput REST API microservices."
    )
    tailor_res = await client.post(
        "/api/v1/ai/tailor-jd",
        json={
            "resumeId": resume_id,
            "jobDescription": jd,
            "targetRole": "Backend Software Engineer",
            "targetCompany": "CloudScale",
        },
        headers=headers,
    )
    assert tailor_res.status_code == 200, tailor_res.text
    tailor_data = tailor_res.json()
    assert 0 <= tailor_data["atsReport"]["score"] <= 100
    assert "Python" in tailor_data["atsReport"]["matchedKeywords"]
    assert len(tailor_data["pendingChanges"]) >= 2

    # 5. Accept first pending change, reject second
    first_change = tailor_data["pendingChanges"][0]
    second_change = tailor_data["pendingChanges"][1]

    apply_res = await client.post(
        f"/api/v1/resumes/{resume_id}/changes/apply",
        json={
            "acceptIds": [first_change["changeId"]],
            "rejectIds": [second_change["changeId"]],
        },
        headers=headers,
    )
    assert apply_res.status_code == 200
    updated_resume = apply_res.json()
    statuses = {c["changeId"]: c["status"] for c in updated_resume["pendingChanges"]}
    assert statuses[first_change["changeId"]] == "accepted"
    assert statuses[second_change["changeId"]] == "rejected"

    # 6. Fast ATS score endpoint
    ats_res = await client.post(
        "/api/v1/ai/ats-score",
        json={"resumeId": resume_id},
        headers=headers,
    )
    assert ats_res.status_code == 200
    assert 0 <= ats_res.json()["atsReport"]["score"] <= 100


@pytest.mark.asyncio
async def test_sse_auto_improve_and_upload_auto_improve(client: AsyncClient) -> None:
    auth = await register_user(client, email="sse@example.com", full_name="SSE Tester")
    headers = auth_headers(auth["accessToken"])

    # Create resume with weak bullet
    created = await client.post(
        "/api/v1/resumes",
        json={
            "title": "SSE Test Resume",
            "cloneFromMaster": False,
            "content": {
                "personalInfo": {"fullName": "SSE Tester", "email": "sse@example.com"},
                "summary": "Short summary.",
                "experience": [
                    {
                        "id": "e1",
                        "company": "Startup",
                        "role": "Developer",
                        "bullets": [{"id": "b1", "text": "Worked on backend services"}],
                    }
                ],
            },
        },
        headers=headers,
    )
    resume_id = created.json()["id"]

    sse_res = await client.post(
        "/api/v1/ai/auto-improve",
        json={
            "resumeId": resume_id,
            "targetJobDescription": "Hiring Python, FastAPI, Kubernetes, and PostgreSQL engineer.",
        },
        headers=headers,
    )
    assert sse_res.status_code == 200
    assert "text/event-stream" in sse_res.headers["content-type"]

    frames = _parse_sse_frames(sse_res.text)
    event_names = [name for name, _ in frames]
    assert "stage" in event_names
    assert "ats_snapshot" in event_names
    assert "change" in event_names
    assert event_names[-1] == "complete"
    complete_payload = frames[-1][1]
    assert complete_payload["resumeId"] == resume_id
    assert complete_payload["progress"] == 100
    assert len(complete_payload["pendingChanges"]) >= 1

    # Also test Use Case 4: Upload PDF + Auto-Improve Everything in one SSE stream
    upload_sse = await client.post(
        "/api/v1/ai/auto-improve/upload",
        files={"file": ("legacy_resume.pdf", _build_sample_pdf_bytes(), "application/pdf")},
        data={"title": "Uploaded Auto-Improved", "job_description": "Python FastAPI Docker AWS"},
        headers=headers,
    )
    assert upload_sse.status_code == 200
    upload_frames = _parse_sse_frames(upload_sse.text)
    assert upload_frames[-1][0] == "complete"
    new_resume_id = upload_frames[-1][1]["resumeId"]

    fetched = await client.get(f"/api/v1/resumes/{new_resume_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Uploaded Auto-Improved"
    assert len(fetched.json()["pendingChanges"]) >= 1
