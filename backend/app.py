from __future__ import annotations

import json
import os
import tempfile
from typing import Any
from uuid import uuid4

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import db, storage
from .ai_generator import smart_generate
from .auth import CurrentUser, get_current_user
from .clause_service import extract_clause
from .config import CORS_ORIGINS, MAX_UPLOAD_BYTES
from .document_parser import StructuredChunk, chunk_text_structured, extract_text
from .embeddings import add_structured_chunks
from .generator import build_pdf
from .indian_law_kb import lookup_section, search_law_by_topic, semantic_search_laws
from .rate_limit import check_ai_limit
from .rag_pipeline import answer_law_question, answer_question, stream_answer_question, stream_law_question, unavailable_message
from .risk_engine import analyze_document

# The API serves only our own site, so its docs pages are not published.
app = FastAPI(title="Legal AI Platform", version="2.0.0", docs_url=None, redoc_url=None, openapi_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS or [],
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


def get_db(user: CurrentUser = Depends(get_current_user)):
    return db.get_user_client(user.access_token), user


def get_db_for_ai(request: Request, ctx=Depends(get_db)):
    """Signed-in user, counted against their AI request limit."""
    # Cloudflare, in front of Render, sets this header itself, so visitors can't fake it.
    check_ai_limit(ctx[1].id, request.headers.get("cf-connecting-ip"))
    return ctx


def _own_document(dbc, user: CurrentUser, document_id: int) -> dict[str, Any]:
    """The user's own document, or 404. Row-level security should already guarantee
    this; checking here too means one bad database policy can't expose files."""
    document = db.get_document(dbc, document_id)
    if not document or document["user_id"] != user.id:
        raise HTTPException(status_code=404, detail="Document not found")
    return document


@app.get("/health")
def health_check() -> dict[str, str]:
    return {"status": "ok"}


class ChatRequest(BaseModel):
    document_id: int
    question: str


class ClauseRequest(BaseModel):
    document_id: int
    clause_type: str


class RiskRequest(BaseModel):
    document_id: int


class GenerateRequest(BaseModel):
    template_type: str
    name: str
    address: str
    issue_description: str
    date: str
    force_generate: bool = False


class LawSearchRequest(BaseModel):
    topic: str
    limit: int = 5


class LawQuestionRequest(BaseModel):
    question: str


def _parse_upload(content: bytes, suffix: str) -> tuple[str, list[StructuredChunk]]:
    """Extract text before anything is stored, so unreadable files are rejected
    with a clear message instead of being saved as an empty "ready" document."""
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = tmp.name
    try:
        text = extract_text(tmp_path)
        chunks = chunk_text_structured(tmp_path)
    except Exception as exc:
        raise HTTPException(status_code=422, detail="We couldn't open this file. It may be damaged or password-protected.") from exc
    finally:
        os.unlink(tmp_path)

    # Postgres text columns reject NUL characters, which some PDFs contain.
    text = text.replace("\x00", "")
    for chunk in chunks:
        chunk.text = chunk.text.replace("\x00", "")
    if not text.strip():
        raise HTTPException(status_code=422, detail="No readable text found. This looks like a scanned document — please upload a version with selectable text.")
    return text, chunks


# Plain `def` so FastAPI runs this slow work in a thread, not on the event loop.
@app.post("/api/documents/upload")
def upload_document(file: UploadFile = File(...), ctx=Depends(get_db)) -> dict[str, Any]:
    dbc, user = ctx
    suffix = ("." + file.filename.rsplit(".", 1)[-1].lower()) if file.filename and "." in file.filename else ""
    if suffix not in {".pdf", ".docx"}:
        raise HTTPException(status_code=400, detail="Only PDF and DOCX files are supported")

    content = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail=f"File too large — max {MAX_UPLOAD_BYTES // (1024 * 1024)}MB")

    text, chunks = _parse_upload(content, suffix)

    storage_name = f"{uuid4().hex}{suffix}"
    storage_path = storage.upload_document_file(dbc, user.id, storage_name, content, file.content_type or "application/octet-stream")
    document = db.insert_document(dbc, user.id, file.filename or storage_name, storage_path, suffix.replace(".", ""))

    try:
        chunk_count = add_structured_chunks(dbc, document["id"], user.id, chunks)
    except Exception as exc:
        print(f"[UPLOAD] Storing chunks failed: {exc}")
        chunk_count = 0
    db.update_document_status(dbc, document["id"], extracted_text=text, chunk_count=chunk_count, upload_status="ready")
    return {"document": db.get_document(dbc, document["id"])}


@app.get("/api/documents")
def list_documents(ctx=Depends(get_db)) -> dict[str, Any]:
    dbc, user = ctx
    return {"documents": db.list_documents(dbc, user.id)}


@app.get("/api/documents/{document_id}")
def get_document(document_id: int, ctx=Depends(get_db)) -> dict[str, Any]:
    dbc, user = ctx
    document = _own_document(dbc, user, document_id)
    return {"document": document}


@app.delete("/api/documents/{document_id}")
def delete_document(document_id: int, ctx=Depends(get_db)) -> dict[str, str]:
    dbc, user = ctx
    document = _own_document(dbc, user, document_id)
    storage.delete_document_file(dbc, document["storage_path"])
    db.delete_document(dbc, document_id)
    return {"message": "Document deleted successfully"}


@app.delete("/api/chat-history/{document_id}")
def delete_chat_history(document_id: int, ctx=Depends(get_db)) -> dict[str, str]:
    dbc, user = ctx
    _own_document(dbc, user, document_id)
    db.delete_chat_history(dbc, user.id, document_id)
    return {"message": "Chat history cleared"}


@app.get("/api/chat-history/{document_id}")
def chat_history(document_id: int, ctx=Depends(get_db)) -> dict[str, Any]:
    dbc, user = ctx
    _own_document(dbc, user, document_id)
    return {"messages": db.get_chat_history(dbc, user.id, document_id, limit=50)}


@app.get("/api/chat-history")
def law_chat_history(ctx=Depends(get_db)) -> dict[str, Any]:
    dbc, user = ctx
    return {"messages": db.get_chat_history(dbc, user.id, None, limit=50)}


@app.delete("/api/chat-history")
def delete_law_chat_history(ctx=Depends(get_db)) -> dict[str, str]:
    dbc, user = ctx
    db.delete_chat_history(dbc, user.id, None)
    return {"message": "Chat history cleared"}


def _stream_and_save(events, dbc, user: CurrentUser, document_id: int | None, question: str):
    """Pass an answer to the browser as it arrives, then save it to the chat."""
    full_answer: list[str] = []
    final_event: dict[str, Any] = {}
    for event in events:
        if event["type"] == "token":
            full_answer.append(event["content"])
        else:
            final_event = event
        yield f"data: {json.dumps(event)}\n\n"
    # Don't save "we're busy" messages as answers; they'd feed into later replies.
    if full_answer and not final_event.get("failed"):
        try:
            db.insert_chat_message(dbc, user.id, document_id, question, "".join(full_answer), final_event.get("sources", []))
        except Exception as exc:  # the user already has their answer
            print(f"[CHAT] Saving failed: {exc}")


@app.post("/api/chat")
def chat(payload: ChatRequest, ctx=Depends(get_db_for_ai)) -> dict[str, Any]:
    dbc, user = ctx
    _own_document(dbc, user, payload.document_id)
    history = db.get_chat_history(dbc, user.id, payload.document_id)
    result = answer_question(dbc, user.id, payload.document_id, payload.question, history=history)
    if not result["failed"]:
        db.insert_chat_message(dbc, user.id, payload.document_id, payload.question, result["answer"], result["sources"])
    return result


@app.post("/api/chat/stream")
def chat_stream(payload: ChatRequest, ctx=Depends(get_db_for_ai)) -> StreamingResponse:
    dbc, user = ctx
    _own_document(dbc, user, payload.document_id)
    history = db.get_chat_history(dbc, user.id, payload.document_id)

    events = stream_answer_question(dbc, user.id, payload.document_id, payload.question, history=history)
    return StreamingResponse(_stream_and_save(events, dbc, user, payload.document_id, payload.question), media_type="text/event-stream")


@app.post("/api/clauses/extract")
def clauses(payload: ClauseRequest, ctx=Depends(get_db_for_ai)) -> dict[str, Any]:
    dbc, user = ctx
    _own_document(dbc, user, payload.document_id)
    try:
        return extract_clause(dbc, user.id, payload.document_id, payload.clause_type)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=unavailable_message(exc)) from exc


@app.post("/api/risk/analyze")
def risk(payload: RiskRequest, ctx=Depends(get_db_for_ai)) -> dict[str, Any]:
    dbc, user = ctx
    _own_document(dbc, user, payload.document_id)
    try:
        return analyze_document(dbc, payload.document_id)
    except Exception as exc:
        raise HTTPException(status_code=503, detail=unavailable_message(exc)) from exc


@app.post("/api/generate-document")
def generate_document(payload: GenerateRequest, ctx=Depends(get_db_for_ai)) -> dict[str, Any]:
    dbc, user = ctx
    result = smart_generate(
        template_type=payload.template_type, name=payload.name, address=payload.address,
        date=payload.date, issue_description=payload.issue_description, force_generate=payload.force_generate,
    )

    if result["status"] == "mismatch":
        c = result["classification"]
        return {"status": "mismatch", "message": c.get("message_to_user", "Your description doesn't match the selected document type."), "suggested_type": c.get("suggested_type"), "mismatch_reason": c.get("mismatch_reason"), "detected_intent": c.get("detected_intent")}
    if result["status"] == "needs_info":
        c = result["classification"]
        return {"status": "needs_info", "message": c.get("message_to_user", "More information is needed to generate this document."), "missing_info": c.get("missing_info", [])}
    if result["status"] == "error":
        raise HTTPException(status_code=502, detail=result.get("error", "Failed to generate document"))

    content = result["content"]
    pdf_bytes = build_pdf(content)
    storage_name = f"{payload.template_type}-{uuid4().hex}.pdf"
    storage_path = storage.upload_generated_file(dbc, user.id, storage_name, pdf_bytes)
    record = db.insert_generated_document(dbc, user.id, payload.template_type, storage_path, payload.model_dump())
    return {"status": "success", "file_id": record["id"], "preview": content, "download_url": f"/api/download/{record['id']}"}


@app.get("/api/generated-documents")
def generated_documents(ctx=Depends(get_db)) -> dict[str, Any]:
    dbc, user = ctx
    return {"generated_documents": db.list_generated_documents(dbc, user.id)}


@app.delete("/api/generated-documents/{file_id}")
def delete_generated_document(file_id: int, ctx=Depends(get_db)) -> dict[str, str]:
    dbc, user = ctx
    record = db.get_generated_document(dbc, file_id)
    if not record or record["user_id"] != user.id:
        raise HTTPException(status_code=404, detail="File not found")
    # Row first: if that is refused, the file must stay downloadable.
    if not db.delete_generated_document(dbc, file_id):
        raise HTTPException(status_code=503, detail="Deleting isn't available right now. Nothing was deleted.")
    storage.delete_generated_file(dbc, record["storage_path"])
    return {"message": "Document deleted successfully"}


@app.delete("/api/account")
def delete_account(ctx=Depends(get_db)) -> dict[str, str]:
    """Permanently delete the caller's files, data and login."""
    dbc, user = ctx
    try:
        db.delete_account(dbc, confirm=False)  # check it's installed before removing files
    except Exception as exc:
        print(f"[ACCOUNT] Deletion unavailable: {exc}")
        raise HTTPException(status_code=503, detail="Account deletion isn't available right now. Nothing was deleted.") from exc
    try:
        storage.delete_all_user_files(dbc, user.id)
        deleted = db.delete_account(dbc, confirm=True)
    except Exception as exc:
        print(f"[ACCOUNT] Deletion failed part-way: {exc}")
        deleted = False
    if not deleted:
        raise HTTPException(status_code=500, detail="We couldn't finish deleting your account. Some files may already be gone. Please try again.")
    return {"message": "Account deleted"}


@app.get("/api/download/{file_id}")
def download(file_id: int, ctx=Depends(get_db)) -> dict[str, str]:
    dbc, user = ctx
    record = db.get_generated_document(dbc, file_id)
    if not record or record["user_id"] != user.id:
        raise HTTPException(status_code=404, detail="File not found")
    url = storage.signed_download_url(dbc, storage.GENERATED_BUCKET, record["storage_path"])
    return {"url": url}


@app.post("/api/law/lookup")
def law_lookup(payload: LawQuestionRequest, _ctx=Depends(get_db)) -> dict[str, Any]:
    result = lookup_section(payload.question)
    if not result:
        return {"found": False, "message": f"Could not find section matching '{payload.question}'. Try formats like 'IPC 420', 'Section 302 IPC', or 'BNS 318'."}
    return result


@app.post("/api/law/search")
def law_search(payload: LawSearchRequest, _ctx=Depends(get_db)) -> dict[str, Any]:
    topic_results = search_law_by_topic(payload.topic, limit=payload.limit)
    semantic_results = semantic_search_laws(payload.topic, limit=payload.limit)
    return {"topic_matches": topic_results, "semantic_matches": semantic_results}


@app.post("/api/law/ask")
def law_ask(payload: LawQuestionRequest, ctx=Depends(get_db_for_ai)) -> dict[str, Any]:
    dbc, user = ctx
    result = answer_law_question(payload.question, db.get_chat_history(dbc, user.id, None))
    if not result["failed"]:
        db.insert_chat_message(dbc, user.id, None, payload.question, result["answer"], [])
    return result


@app.post("/api/law/ask/stream")
def law_ask_stream(payload: LawQuestionRequest, ctx=Depends(get_db_for_ai)) -> StreamingResponse:
    dbc, user = ctx
    events = stream_law_question(payload.question, db.get_chat_history(dbc, user.id, None))
    return StreamingResponse(_stream_and_save(events, dbc, user, None, payload.question), media_type="text/event-stream")
