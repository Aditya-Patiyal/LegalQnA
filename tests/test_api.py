import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import app as api
from backend import db, rate_limit
from backend.auth import CurrentUser


@pytest.fixture(autouse=True)
def fresh_limits():
    rate_limit._requests.clear()


@pytest.fixture
def client():
    api.app.dependency_overrides[api.get_db] = lambda: (None, CurrentUser("me", "e", "t"))
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_api_docs_are_not_public(path):
    assert TestClient(api.app).get(path).status_code == 404


@pytest.mark.parametrize("method, path", [
    ("GET", "/api/documents"), ("GET", "/api/chat-history"), ("DELETE", "/api/chat-history"),
    ("DELETE", "/api/account"), ("POST", "/api/law/ask/stream"), ("POST", "/api/risk/analyze"),
])
def test_login_is_required(method, path):
    assert TestClient(api.app).request(method, path, json={}).status_code == 401


def test_other_peoples_documents_are_not_found(client, monkeypatch):
    monkeypatch.setattr(db, "get_document", lambda *a: {"id": 1, "user_id": "someone else"})
    assert client.get("/api/documents/1").status_code == 404
    assert client.get("/api/chat-history/1").status_code == 404


def test_risk_failure_is_reported(client, monkeypatch):
    monkeypatch.setattr(db, "get_document", lambda *a: {"id": 1, "user_id": "me", "extracted_text": "x"})
    assert client.post("/api/risk/analyze", json={"document_id": 1}).status_code == 503


@pytest.mark.parametrize("failed", [False, True])
def test_law_chats_are_remembered_unless_they_failed(client, monkeypatch, failed):
    saved, seen = [], []
    history = [{"role": "user", "content": "earlier"}]
    monkeypatch.setattr(db, "get_chat_history", lambda *a, **k: history)
    monkeypatch.setattr(db, "insert_chat_message", lambda *a: saved.append(a[1:5]))

    def answer(question, past):
        seen.append(past)
        yield {"type": "token", "content": "hi"}
        yield {"type": "done", "failed": failed}

    monkeypatch.setattr(api, "stream_law_question", answer)
    client.post("/api/law/ask/stream", json={"question": "q"})
    assert seen == [history]
    assert saved == ([] if failed else [("me", None, "q", "hi")])


def test_new_accounts_do_not_reset_the_connection_limit():
    for i in range(rate_limit.AI_REQUESTS_PER_DAY_PER_IP):
        rate_limit.check_ai_limit(f"user{i}", "1.2.3.4")
    with pytest.raises(HTTPException) as error:
        rate_limit.check_ai_limit("brand new", "1.2.3.4")
    assert error.value.status_code == 429
    rate_limit.check_ai_limit("brand new", "5.6.7.8")


def test_per_minute_limit():
    for _ in range(rate_limit.AI_REQUESTS_PER_MINUTE):
        rate_limit.check_ai_limit("me", None)
    with pytest.raises(HTTPException):
        rate_limit.check_ai_limit("me", None)
