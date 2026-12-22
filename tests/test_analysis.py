from types import SimpleNamespace

import pytest

from backend import clause_service, db, risk_engine


def fake_ai(reply, prompts=None):
    def create(**kwargs):
        if prompts is not None:
            prompts.append(kwargs["messages"][0]["content"])
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))])
    return lambda: SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))


RISK_REPLY = '{"risk_score": 4, "findings": ["Clause 2"], "summary": "Fine."}'


def analyze(monkeypatch, text, reply=RISK_REPLY):
    monkeypatch.setattr(db, "get_document", lambda *a: {"extracted_text": text})
    monkeypatch.setattr(risk_engine, "get_groq_client", fake_ai(reply))
    return risk_engine.analyze_document(None, 1)


def test_short_document_is_fully_checked(monkeypatch):
    assert analyze(monkeypatch, "short")["percent_checked"] == 100


@pytest.mark.parametrize("text", ["a" * 100_000, "क" * 20_000])
def test_long_document_says_how_much_was_checked(monkeypatch, text):
    assert 1 <= analyze(monkeypatch, text)["percent_checked"] < 100


@pytest.mark.parametrize("reply", [RuntimeError("busy"), "not json", ""])
def test_risk_never_guesses_when_the_ai_fails(monkeypatch, reply):
    with pytest.raises(Exception):
        analyze(monkeypatch, "Tenant shall not pay any penalty.", reply)


@pytest.mark.parametrize("ending, level", [("RISK: Low", "Low"), ("**RISK: High**", "High"), ("**RISK:** Medium.", "Medium")])
def test_clause_rating_comes_from_the_ai(monkeypatch, ending, level):
    monkeypatch.setattr(clause_service, "_groq_client", fake_ai(f"It means nothing is owed.\n\n{ending}"))
    assert clause_service._explain_with_groq("penalty", "No penalty shall apply") == ("It means nothing is owed.", level)


def test_clause_is_not_rated_when_the_ai_fails(monkeypatch):
    monkeypatch.setattr(clause_service, "_groq_client", fake_ai(RuntimeError("busy")))
    assert clause_service._explain_with_groq("penalty", "x") is None
