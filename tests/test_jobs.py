"""Unit tests for Phase 9: Job Search Foundation (jobs.py)."""

import json
from pathlib import Path
from unittest.mock import MagicMock, patch
import pytest

from agent.jobs import (
    fetch_greenhouse_jobs,
    fetch_lever_jobs,
    init_jobs_db,
    list_jobs,
    save_job,
    score_job,
    update_job_status,
)
from agent.tools.web_search import _UNTRUSTED_MARKER


@pytest.fixture
def temp_jobs_db(tmp_path):
    """Fixture providing an isolated jobs database for testing."""
    db_file = tmp_path / "test_jobs.db"
    init_jobs_db(db_file)
    return db_file


def test_save_job_and_deduplication(temp_jobs_db):
    """Verify job saving and strict deduplication by URL."""
    res1 = save_job(
        company="Stripe",
        role="Software Engineer Intern",
        url="https://stripe.com/jobs/12345",
        source="greenhouse",
        score=85,
        notes="Applied via website",
        db_path=temp_jobs_db,
    )
    assert "SUCCESS" in res1
    assert "Saved job" in res1

    # Second call with the same URL must deduplicate and not raise
    res2 = save_job(
        company="Stripe",
        role="Software Engineer Intern",
        url="https://stripe.com/jobs/12345",
        source="greenhouse",
        db_path=temp_jobs_db,
    )
    assert "NOTICE" in res2
    assert "deduplicated" in res2.lower()

    # List jobs to verify only 1 job exists
    listing = list_jobs(db_path=temp_jobs_db)
    assert "Stripe" in listing
    assert listing.count("https://stripe.com/jobs/12345") == 1


def test_list_jobs_filtering(temp_jobs_db):
    """Verify list_jobs filters by status and min_score."""
    save_job(company="A", role="Dev", url="https://a.com", score=90, db_path=temp_jobs_db)
    save_job(company="B", role="QA", url="https://b.com", score=50, db_path=temp_jobs_db)

    # Filter min_score=80
    high_scoring = list_jobs(min_score=80, db_path=temp_jobs_db)
    assert "Company: A" in high_scoring or "• [#1] Dev at A" in high_scoring
    assert "https://b.com" not in high_scoring

    # Filter by status
    update_job_status("https://a.com", status="applied", db_path=temp_jobs_db)
    applied_list = list_jobs(status="applied", db_path=temp_jobs_db)
    assert "https://a.com" in applied_list
    assert "https://b.com" not in applied_list


def test_update_job_status(temp_jobs_db):
    """Verify status updates and rejection of invalid status values."""
    save_job(company="Google", role="SWE", url="https://google.com/jobs/99", db_path=temp_jobs_db)

    # Valid status update
    res = update_job_status(
        url="https://google.com/jobs/99",
        status="shortlisted",
        notes="Interview scheduled",
        resume_version="resume_swe.pdf",
        db_path=temp_jobs_db,
    )
    assert "SUCCESS" in res
    assert "shortlisted" in res

    # Invalid status rejection
    invalid_res = update_job_status(
        url="https://google.com/jobs/99",
        status="non_existent_status",
        db_path=temp_jobs_db,
    )
    assert "ERROR" in invalid_res
    assert "Invalid status" in invalid_res


def test_fetch_greenhouse_jobs_untrusted_wrapped():
    """Verify Greenhouse jobs fetch wraps output in untrusted delimiters."""
    fake_payload = {
        "jobs": [
            {
                "id": 1,
                "title": "Software Engineer Intern",
                "absolute_url": "https://boards.greenhouse.io/test/jobs/1",
                "location": {"name": "Remote, US"},
            },
            {
                "id": 2,
                "title": "Accountant",
                "absolute_url": "https://boards.greenhouse.io/test/jobs/2",
                "location": {"name": "New York, NY"},
            },
        ]
    }
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(fake_payload).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_resp):
        res = fetch_greenhouse_jobs("testcompany")
        assert _UNTRUSTED_MARKER in res
        assert "</untrusted_web_content>" in res
        assert "Software Engineer Intern" in res
        assert "https://boards.greenhouse.io/test/jobs/1" in res


def test_fetch_lever_jobs_untrusted_wrapped():
    """Verify Lever jobs fetch wraps output in untrusted delimiters."""
    fake_payload = [
        {
            "id": "abc-123",
            "text": "Full Stack Developer Intern",
            "hostedUrl": "https://jobs.lever.co/testcompany/abc-123",
            "categories": {"location": "San Francisco, CA", "team": "Engineering"},
        }
    ]
    mock_resp = MagicMock()
    mock_resp.read.return_value = json.dumps(fake_payload).encode("utf-8")
    mock_resp.__enter__.return_value = mock_resp

    with patch("urllib.request.urlopen", return_value=mock_resp):
        res = fetch_lever_jobs("testcompany")
        assert _UNTRUSTED_MARKER in res
        assert "</untrusted_web_content>" in res
        assert "Full Stack Developer Intern" in res
        assert "https://jobs.lever.co/testcompany/abc-123" in res


def test_score_job_returns_structured_json(temp_jobs_db):
    """Verify score_job returns structured JSON with score, reasons, and missing skills."""
    save_job(company="Acme", role="Backend Intern", url="https://acme.com/backend", db_path=temp_jobs_db)

    jd_text = (
        "We are looking for a Software Engineer Intern with strong Python, FastAPI, and Docker experience. "
        "Knowledge of Kubernetes and GraphQL is a plus."
    )

    score_json_str = score_job(job_description=jd_text, job_url="https://acme.com/backend", db_path=temp_jobs_db)
    data = json.loads(score_json_str)

    assert "score" in data
    assert isinstance(data["score"], int)
    assert 0 <= data["score"] <= 100
    assert "reasons" in data
    assert len(data["reasons"]) > 0
    assert "matched_skills" in data
    assert "python" in [s.lower() for s in data["matched_skills"]]
    assert "missing_skills" in data

    # Check that score in DB was updated
    listing = list_jobs(db_path=temp_jobs_db)
    assert f"Score: {data['score']}/100" in listing
