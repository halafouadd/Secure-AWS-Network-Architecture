"""Unit tests for the portal. They use SQLite, so no AWS account is needed."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app", "portal"))
from app import create_app  # noqa: E402
from services import TRANSITIONS  # noqa: E402


@pytest.fixture
def client(tmp_path):
    app = create_app({"TESTING": True, "DB_HOST": "", "SQLITE_PATH": str(tmp_path / "test.db")})
    return app.test_client()


def new_request(client, **overrides):
    body = {"branch_id": 2, "title": "Printer not reachable", "priority": "high"}
    body.update(overrides)
    return client.post("/api/requests", json=body)


def test_health_reports_database(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok", "db": True}


def test_pages_render(client):
    assert client.get("/").status_code == 200
    assert b"New request" in client.get("/requests").data


def test_branches_are_seeded(client):
    assert len(client.get("/api/branches").get_json()) == 3


def test_create_and_read_request(client):
    created = new_request(client)
    assert created.status_code == 201
    request_id = created.get_json()["request_id"]
    detail = client.get(f"/api/requests/{request_id}").get_json()
    assert detail["status"] == "open"
    assert detail["branch"] == "Smart Village office"
    assert len(detail["history"]) == 1


@pytest.mark.parametrize("body", [
    {"title": "ab"},                          # too short
    {"title": "x" * 121},                     # too long
    {"priority": "urgent"},                   # unknown priority
    {"branch_id": 999},                       # unknown branch
    {"branch_id": "2"},                       # wrong type
])
def test_invalid_input_is_rejected(client, body):
    response = new_request(client, **body)
    assert response.status_code == 400
    assert response.get_json()["error"]["code"] == "VALIDATION"


def test_body_must_be_json(client):
    response = client.post("/api/requests", data="title=x")
    assert response.status_code == 400


def test_allowed_status_path(client):
    request_id = new_request(client).get_json()["request_id"]
    for status in ("in_progress", "resolved", "closed"):
        response = client.patch(f"/api/requests/{request_id}", json={"status": status})
        assert response.status_code == 200
        assert response.get_json()["status"] == status
    assert len(client.get(f"/api/requests/{request_id}").get_json()["history"]) == 4


def test_every_transition_matches_the_state_diagram(client):
    """Try every pair of states and compare with the TRANSITIONS table."""
    paths = {"open": [], "in_progress": ["in_progress"], "resolved": ["in_progress", "resolved"],
             "closed": ["in_progress", "resolved", "closed"], "rejected": ["rejected"]}
    for start, steps in paths.items():
        for target in TRANSITIONS:
            request_id = new_request(client).get_json()["request_id"]
            for step in steps:
                assert client.patch(f"/api/requests/{request_id}", json={"status": step}).status_code == 200
            response = client.patch(f"/api/requests/{request_id}", json={"status": target})
            expected = 200 if target in TRANSITIONS[start] else 409
            assert response.status_code == expected, f"{start} -> {target}"


def test_filter_and_bad_filter(client):
    new_request(client)
    assert len(client.get("/api/requests?status=open").get_json()) == 1
    assert client.get("/api/requests?status=resolved").get_json() == []
    assert client.get("/api/requests?status=nope").status_code == 400
    assert client.get("/api/requests?page=abc").status_code == 400


def test_sql_injection_text_is_stored_as_plain_text(client):
    title = "x'); DROP TABLE service_request;--"
    request_id = new_request(client, title=title).get_json()["request_id"]
    assert client.get(f"/api/requests/{request_id}").get_json()["title"] == title
    assert client.get("/api/requests").status_code == 200


def test_html_is_escaped_on_pages(client):
    new_request(client, title="<script>alert(1)</script>")
    page = client.get("/requests").data
    assert b"<script>alert(1)</script>" not in page
    assert b"&lt;script&gt;" in page


def test_writes_through_the_public_load_balancer_are_refused(client):
    """The ALB adds X-Amzn-Trace-Id, so its presence marks the public path."""
    headers = {"X-Amzn-Trace-Id": "Root=1-abc"}
    response = client.post("/api/requests", json={"branch_id": 1, "title": "From outside"}, headers=headers)
    assert response.status_code == 403
    assert response.get_json()["error"]["code"] == "EXTERNAL_WRITE"
    assert client.get("/api/requests", headers=headers).status_code == 200


def test_errors_have_request_id_and_no_stack_trace(client):
    response = client.get("/api/requests/9999")
    error = response.get_json()["error"]
    assert response.status_code == 404
    assert len(error["request_id"]) == 8
    assert "Traceback" not in response.get_data(as_text=True)


def test_security_headers(client):
    headers = client.get("/").headers
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in headers["Content-Security-Policy"]


def test_directory_not_configured(client):
    assert client.get("/api/directory").status_code == 503
