import os
import re

import pytest
from fastapi.testclient import TestClient

from backend.app.config import settings
from backend.app.db import engine
from backend.app.generation import Completion
from backend.app.main import app
from backend.app.worker import claim, process

pytestmark = pytest.mark.skipif(
    os.getenv("RAG_TEST_DATABASE") != "1", reason="Requires a dedicated migrated test database"
)


class DeterministicEmbedding:
    identity = "test@1"

    def offsets(self, text):
        return [match.span() for match in re.finditer(r"\S+", text)]

    def documents(self, texts):
        return [self.query(text) for text in texts]

    def query(self, text):
        return [1.0, 0.0, *([0.0] * 382)] if "rotation" in text else [0.0, 1.0, *([0.0] * 382)]


def test_database_api_lifecycle(monkeypatch):
    provider = DeterministicEmbedding()
    monkeypatch.setenv("RAG_JWT_SECRET", "x" * 48)
    monkeypatch.setattr("backend.app.worker.embedder", lambda: provider)
    monkeypatch.setattr("backend.app.retrieval.embedder", lambda: provider)

    def mock_completion(self, messages, temperature):
        assert "rotation" in messages[1]["content"]
        return Completion("Key rotation takes place every 90 days [S1].", 25, 12)

    monkeypatch.setattr("backend.app.generation.Ollama.complete", mock_completion)
    settings.cache_clear()
    engine.cache_clear()
    client = TestClient(app)
    from uuid import uuid4

    def register():
        response = client.post(
            "/v1/auth/register",
            json={"email": f"{uuid4().hex}@example.com", "password": "a lengthy test password"},
        )
        assert response.status_code == 201, response.text
        return {"Authorization": "Bearer " + response.json()["access_token"]}

    owner, outsider = register(), register()
    response = client.post("/v1/knowledge-bases", headers=owner, json={"name": "Operations"})
    assert response.status_code == 201, response.text
    kb = response.json()["id"]
    try:

        def upload(filename, content):
            response = client.post(
                "/v1/documents",
                headers=owner,
                data={"kb_id": kb},
                files=[("files", (filename, content))],
            )
            assert response.status_code == 202, response.text
            return response.json()[0]

        upload_result = upload(
            "rotation.md", b"# Rotation\nKey rotation takes place every 90 days."
        )
        assert upload("copy.md", b"# Rotation\nKey rotation takes place every 90 days.")[
            "duplicate"
        ]
        job = claim()
        assert job is not None and str(job["id"]) == upload_result["job_id"]
        process(job)
        doc = upload_result["id"]
        status = client.get(f"/v1/documents/{doc}", headers=owner).json()
        assert status["status"] == "complete", status
        assert status["chunks"] == 1
        assert (
            client.get("/v1/documents", headers=owner, params={"kb_id": kb}).json()[0]["id"] == doc
        )
        body = {"kb_id": kb, "question": "key rotation"}
        for mode in ["semantic", "keyword", "hybrid"]:
            response = client.post("/v1/retrieve", headers=owner, json=dict(body, strategy=mode))
            assert response.status_code == 200, response.text
            assert response.json()[0]["document_id"] == doc
        for action, path in [
            ("GET", f"/v1/documents/{doc}"),
            ("DELETE", f"/v1/documents/{doc}"),
            ("GET", f"/v1/ingestion-jobs/{upload_result['job_id']}"),
        ]:
            assert client.request(action, path, headers=outsider).status_code == 404
        assert client.post("/v1/retrieve", headers=outsider, json=body).status_code == 404
        result = client.post("/v1/query", headers=owner, json=body)
        assert result.status_code == 200, result.text
        assert result.json()["citations"][0]["document_id"] == doc
        conversation = result.json()["conversation_id"]
        assert client.get(f"/v1/conversations/{conversation}", headers=outsider).status_code == 404
        assert (
            client.post(
                "/v1/feedback",
                headers=owner,
                json={
                    "message_id": result.json()["message_id"],
                    "rating": 1,
                },
            ).status_code
            == 204
        )
        stream = client.post(
            "/v1/query/stream", headers=owner, json=dict(body, conversation_id=conversation)
        )
        assert "event: delta" in stream.text and "event: answer" in stream.text
        response = client.post(f"/v1/documents/{doc}/reindex", headers=owner, json={})
        assert response.status_code == 202
        assert (
            client.post(f"/v1/documents/{doc}/reindex", headers=owner, json={}).status_code == 409
        )
        next_job = claim()
        assert next_job is not None
        process(next_job)
        assert client.delete(f"/v1/documents/{doc}", headers=owner).status_code == 204
        history = client.get(f"/v1/conversations/{conversation}", headers=owner).json()
        assert all(
            not message["citations"] and "source was deleted" in message["answer"]
            for message in history["messages"]
        )
        assert client.post("/v1/query", headers=owner, json=body).json()["unsupported"]
    finally:
        assert client.delete(f"/v1/knowledge-bases/{kb}", headers=owner).status_code == 204
        settings.cache_clear()
        engine.cache_clear()
