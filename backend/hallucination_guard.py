"""Post-generation hallucination guard for legal AI responses.

Extracts law citations from AI-generated text, verifies each against the
indian_law_kb knowledge base, and appends a warning for unverified
references before the answer reaches the user.
"""
from __future__ import annotations

import re
from typing import Any

from .indian_law_kb import lookup_section

# ---------------------------------------------------------------------------
# 1. Extract citations from AI output
# ---------------------------------------------------------------------------

# Maps commonly-seen act names in AI output to the short codes used by lookup_section()
_ACT_NORMALIZE: dict[str, str] = {
    "indian penal code": "IPC",
    "bharatiya nyaya sanhita": "BNS",
    "code of criminal procedure": "CrPC",
    "criminal procedure code": "CrPC",
    "bharatiya nagarik suraksha sanhita": "BNSS",
    "bharatiya sakshya adhiniyam": "BSA",
    "evidence act": "BSA",
    "indian evidence act": "BSA",
    "consumer protection act": "CPA",
    "negotiable instruments act": "NI Act",
    "information technology act": "IT Act",
    "constitution of india": "COI",
    "constitution": "COI",
    "transfer of property act": "TPA",
    "right to information act": "RTI",
    "industrial disputes act": "IDA",
    "indian contract act": "ICA",
    "contract act": "ICA",
    "protection of children from sexual offences act": "POCSO",
    "protection of women from domestic violence act": "PWDVA",
    "domestic violence act": "PWDVA",
}

_ACT_CODES = r"IPC|BNSS|BNS|CrPC|BSA|POCSO|PWDVA|NI Act|IT Act|RTI|IDA|ICA|CPA|TPA|COI"
_ACT_NAMES = "|".join(re.escape(name) for name in sorted(_ACT_NORMALIZE, key=len, reverse=True))
_SECTION = r"(\d+[A-Za-z]*(?:\(\w+\))*)"

# Patterns that capture (section_number, act_identifier) pairs
_CITATION_PATTERNS: list[re.Pattern[str]] = [
    # "Section 420 of the Indian Penal Code", "Section 302 IPC", "Sec. 138 NI Act",
    # plus acts we don't know ("Section 13 of the Hindu Marriage Act") so they get flagged.
    re.compile(
        rf"(?i:\b(?:Section|Sec\.?))\s*{_SECTION},?\s+(?i:of\s+)?(?i:the\s+)?"
        rf"((?i:{_ACT_NAMES}|{_ACT_CODES})\b"
        r"|[A-Z]\w*(?:\s+(?:of|and|for|from|[A-Z]\w*)){0,8}?\s+(?:Act|Code|Sanhita|Adhiniyam)\b)",
    ),
    # "IPC 420", "BNS 318", "CrPC 154" (but not a year, as in "BNS 2023")
    re.compile(
        rf"\b({_ACT_CODES})\s+(?:Section|Sec\.?)?\s*(?!\d{{4}}\b){_SECTION}",
        re.IGNORECASE,
    ),
    # "Article 21", "Article 14"
    re.compile(r"\bArticle\s+(\d+[A-Za-z]*)\b", re.IGNORECASE),
]


def _normalize_act(raw_act: str) -> str:
    """Normalize a free-text act name to its short code."""
    cleaned = raw_act.strip().rstrip(".,;:")
    upper = cleaned.upper()
    # Already a short code?
    if upper in {
        "IPC", "BNS", "CRPC", "BNSS", "BSA", "POCSO", "PWDVA",
        "NI ACT", "IT ACT", "RTI", "IDA", "ICA", "CPA", "TPA", "COI",
    }:
        return upper if upper not in ("NI ACT", "IT ACT") else cleaned.upper()
    # Try the long-name map
    lower = cleaned.lower()
    for pattern, short in _ACT_NORMALIZE.items():
        if pattern in lower:
            return short
    return cleaned


def extract_citations(answer: str) -> list[dict[str, str]]:
    """Extract law section citations from an AI-generated answer.

    Returns a list of dicts: {"section": "420", "act": "IPC", "raw": "Section 420 IPC"}
    """
    seen: set[tuple[str, str]] = set()
    citations: list[dict[str, str]] = []

    for pattern in _CITATION_PATTERNS:
        for match in pattern.finditer(answer):
            groups = match.groups()
            if len(groups) == 1:
                # Article pattern — only section captured
                section = groups[0]
                act = "COI"
            elif pattern == _CITATION_PATTERNS[1]:
                # Act-first pattern: (act, section)
                act = _normalize_act(groups[0])
                section = groups[1]
            else:
                # Section-first pattern: (section, act)
                section = groups[0]
                act = _normalize_act(groups[1])

            key = (section.upper(), act.upper())
            if key not in seen:
                seen.add(key)
                citations.append({
                    "section": section,
                    "act": act,
                    "raw": match.group(0).strip(),
                })

    return citations


# ---------------------------------------------------------------------------
# 2. Verify citations against the knowledge base
# ---------------------------------------------------------------------------

def verify_citations(citations: list[dict[str, str]]) -> list[dict[str, Any]]:
    """Look each citation up in the KB and mark whether it was found."""
    return [
        {**cite, "verified": lookup_section(f"{cite['act']} {cite['section']}") is not None}
        for cite in citations
    ]


# ---------------------------------------------------------------------------
# 3. Guard the full response
# ---------------------------------------------------------------------------

def guard_response(answer: str, question: str) -> str:
    """Append a warning for any cited section that isn't in the knowledge base.

    This is the main entry point. Call after the LLM generates its response
    but before returning it to the user.
    """
    unverified = [c for c in verify_citations(extract_citations(answer)) if not c["verified"]]
    if not unverified:
        return answer
    refs = ", ".join(f'"{c["raw"]}"' for c in unverified)
    return (
        f"{answer}\n\n---\n⚠️ **Verification Note:** The reference(s) {refs} could not be "
        f"verified against our legal database. Please confirm with a qualified lawyer."
    )
