from __future__ import annotations

import io
from html import escape

import fitz
import markdown

TEMPLATES = {
    "complaint_letter": "COMPLAINT LETTER\n\nDate: {date}\n\nFrom:\n{name}\n{address}\n\nSubject: Complaint\n\nI am writing to raise the following complaint:\n{issue_description}\n\nI request timely resolution of this matter.\n\nSincerely,\n{name}",
    "rental_agreement": "RENTAL AGREEMENT\n\nDate: {date}\n\nThis Rental Agreement is made with {name}, residing at {address}.\n\nTerms:\n{issue_description}\n\nBoth parties agree to comply with the rental terms stated above.",
}


def render_template(template_type: str, payload: dict[str, str]) -> str:
    template = TEMPLATES.get(template_type)
    if not template:
        raise ValueError("Unsupported template type")
    return template.format(**payload)


PDF_CSS = """
body { font-family: sans-serif; font-size: 11px; line-height: 1.45; }
h1 { font-size: 17px; } h2 { font-size: 14px; } h3, h4 { font-size: 12px; }
td, th { padding: 4px; border: 1px solid #999; text-align: left; }
"""

FOOTER = "This platform provides AI-generated legal assistance and does not replace a licensed lawyer."


def build_pdf(content: str) -> bytes:
    """Render the drafted Markdown to an A4 PDF. MuPDF supplies fallback fonts,
    so the rupee sign and Indian scripts print correctly."""
    # Escape first: the draft contains user text, which must never act as HTML.
    body = markdown.markdown(escape(content, quote=False), extensions=["tables", "nl2br", "sane_lists"])
    story = fitz.Story(html=body, user_css=PDF_CSS)
    page_rect = fitz.paper_rect("a4")
    buffer = io.BytesIO()
    writer = fitz.DocumentWriter(buffer)
    more = True
    while more:
        device = writer.begin_page(page_rect)
        more, _ = story.place(page_rect + (50, 50, -50, -60))
        story.draw(device)
        writer.end_page()
    writer.close()

    document = fitz.open("pdf", buffer.getvalue())
    for page in document:
        page.insert_text((50, page_rect.height - 30), FOOTER, fontsize=8)
    document.subset_fonts()
    return document.tobytes(garbage=4, deflate=True)
