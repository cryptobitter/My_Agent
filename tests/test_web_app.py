"""Unit tests for the zero-dependency Web UI endpoints."""

import json
from unittest.mock import MagicMock, patch
from io import BytesIO

from web_app import AgentHTTPHandler
from agent.config import WORKSPACE_DIR


def _make_handler(method: str, path: str, body: dict | None = None) -> tuple[AgentHTTPHandler, BytesIO]:
    """Helper to instantiate and invoke AgentHTTPHandler with mock request/response streams."""
    out = BytesIO()
    req = MagicMock()

    body_bytes = json.dumps(body).encode("utf-8") if body else b""
    rfile = BytesIO(body_bytes)

    handler = AgentHTTPHandler.__new__(AgentHTTPHandler)
    handler.command = method
    handler.path = path
    handler.headers = {"Content-Length": str(len(body_bytes))}
    handler.rfile = rfile
    handler.wfile = out
    handler.request = req

    # Mock send_response, send_header, end_headers
    handler.send_response = MagicMock()
    handler.send_header = MagicMock()
    handler.end_headers = MagicMock()

    return handler, out


def test_get_index_html():
    """Verify GET / returns HTML content."""
    handler, out = _make_handler("GET", "/")
    handler.do_GET()

    handler.send_response.assert_called_with(200)
    html_output = out.getvalue().decode("utf-8")
    assert "<!DOCTYPE html>" in html_output
    assert "my-agent Workspace" in html_output


def test_get_api_sessions():
    """Verify GET /api/sessions returns session list."""
    with patch("web_app.list_sessions", return_value=[{"session_id": "s1", "message_count": 2, "updated_at": "now"}]):
        handler, out = _make_handler("GET", "/api/sessions")
        handler.do_GET()

        handler.send_response.assert_called_with(200)
        data = json.loads(out.getvalue().decode("utf-8"))
        assert len(data) == 1
        assert data[0]["session_id"] == "s1"


def test_get_api_files():
    """Verify GET /api/files returns workspace file list."""
    test_file = WORKSPACE_DIR / "web_test_file.txt"
    test_file.write_text("hello web", encoding="utf-8")

    try:
        handler, out = _make_handler("GET", "/api/files")
        handler.do_GET()

        handler.send_response.assert_called_with(200)
        data = json.loads(out.getvalue().decode("utf-8"))
        names = [f["name"] for f in data]
        assert "web_test_file.txt" in names
    finally:
        if test_file.exists():
            test_file.unlink()


def test_post_api_sync():
    """Verify POST /api/sync triggers cloud sync."""
    mock_res = {"status": "success", "synced_files": ["f.py"], "db_backup": "b.db"}
    with patch("web_app.sync_all", return_value=mock_res):
        handler, out = _make_handler("POST", "/api/sync")
        handler.do_POST()

        handler.send_response.assert_called_with(200)
        data = json.loads(out.getvalue().decode("utf-8"))
        assert data["status"] == "success"


def test_post_api_chat():
    """Verify POST /api/chat runs agent and returns reply."""
    with patch("web_app.run_agent", return_value="Here is your answer."):
        handler, out = _make_handler("POST", "/api/chat", {"goal": "hello", "session_id": "test_s"})
        handler.do_POST()

        handler.send_response.assert_called_with(200)
        data = json.loads(out.getvalue().decode("utf-8"))
        assert data["reply"] == "Here is your answer."
