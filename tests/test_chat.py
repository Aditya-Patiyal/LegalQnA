import pytest

from backend import rag_pipeline as rag


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(rag, "semantic_search_laws", lambda *a, **k: [])


@pytest.mark.parametrize("question, expected", [
    ("What does section 5 of my lease say?", "document_only"),
    ("What is the penalty if I leave early?", "document_only"),
    ("Is this clause valid under Indian law?", "document_plus_law"),
    ("Does this breach IPC 406?", "document_plus_law"),
])
def test_when_a_document_question_also_needs_the_law(question, expected):
    assert rag.detect_query_type(question) == expected


@pytest.mark.parametrize("question", ["What is Section 420 IPC?", "What does section 5 of my lease say?"])
def test_the_selected_document_is_always_read(monkeypatch, question):
    sent = []
    monkeypatch.setattr(rag, "_resolve_doc_sources", lambda *a: [{"id": "1", "text": "THE LEASE TEXT", "metadata": {}}])
    monkeypatch.setattr(rag, "generate_llm_response", lambda messages: sent.extend(messages) or "ok")
    rag.answer_question(None, "user", 1, question)
    assert "THE LEASE TEXT" in sent[1]["content"]


def test_follow_up_questions_use_the_previous_section():
    history = [{"role": "user", "content": "What is Section 420 IPC?"}, {"role": "assistant", "content": "Cheating."}]
    lookups, _ = rag.get_law_context("What is the punishment for it?", history)
    assert lookups[0]["section"] == "420"
    lookups, _ = rag.get_law_context("How do I file a consumer complaint?", history)
    assert not lookups


def test_new_law_and_its_punishment_reach_the_ai():
    context = rag.format_law_context(*rag.get_law_context("criminal breach of trust"))
    assert "Section 316(2) of Bharatiya Nyaya Sanhita" in context
    assert "up to 5 years" in context
