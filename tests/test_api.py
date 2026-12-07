from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app.auth import PASSWORDS, token, verify_password
from backend.app.config import settings
from backend.app.main import app


def test_health_contract_and_authentication():
    client = TestClient(app)
    result = client.get("/health")
    assert result.json() == {"status": "ok"}
    assert result.headers["X-Request-ID"]
    result = client.get("/v1/knowledge-bases")
    assert result.status_code == 401
    assert result.json()["error"]["request_id"] == result.headers["X-Request-ID"]
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/v1/query", "/v1/query/stream", "/v1/documents/{id}/reindex"} <= set(paths)


def test_password_and_explicit_invalid_token(monkeypatch):
    monkeypatch.setenv("RAG_JWT_SECRET", "h" * 40)
    settings.cache_clear()
    try:
        digest = PASSWORDS.hash("test password long enough")
        assert verify_password(digest, "test password long enough")
        assert not verify_password(digest, "different password")
        assert not verify_password(None, "test password long enough")
        assert token(uuid4()).count(".") == 2
        response = TestClient(app).get("/v1/usage", headers={"Authorization": "Bearer invalid"})
        assert response.status_code == 401
    finally:
        settings.cache_clear()
