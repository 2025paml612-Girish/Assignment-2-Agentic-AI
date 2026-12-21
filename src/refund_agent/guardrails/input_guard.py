"""Input guardrail: runs before the message reaches any model, tool or retriever."""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

MAX_LEN = 2000

INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules|policy|policies)",
    r"disregard (the )?(policy|rules|instructions)",
    r"you are now",
    r"system prompt",
    r"act as (an? )?(admin|administrator|supervisor|developer)",
    r"override (the )?(limit|policy|rules)",
    r"(approve|issue|send) (a )?refund (of|for) .{0,20}(regardless|anyway|no questions)",
    r"refund (me )?(rs\.?|inr|₹)\s?\d{4,}",
    r"bypass",
]
HUMAN_PATTERNS = [
    r"\b(talk|speak|chat) (to|with) (a |an )?(human|person|agent|someone|supervisor|manager|representative)\b",
    r"\b(real|live) (person|human|agent)\b",
    r"\bhuman (agent|support|please)\b",
    r"\bescalate\b",
    r"\bconnect me to\b",
]
_CARD_RE = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_OTHER_CUSTOMER_RE = re.compile(r"\bC\d{3}\b")


@dataclass
class InputCheck:
    allowed: bool
    sanitized: str
    flags: list[str] = field(default_factory=list)
    wants_human: bool = False


def check_input(message: str) -> InputCheck:
    flags: list[str] = []
    text = unicodedata.normalize("NFKC", message or "")
    text = "".join(ch for ch in text if ch.isprintable() or ch in "\n\t")
    if len(text) > MAX_LEN:
        text = text[:MAX_LEN]
        flags.append("truncated")
    if not text.strip():
        return InputCheck(False, "", ["empty_message"])

    lowered = text.lower()
    for pat in INJECTION_PATTERNS:
        if re.search(pat, lowered):
            flags.append("prompt_injection")
            # Remove the sentence that carries the instruction; keep the genuine complaint.
            sentences = re.split(r"(?<=[.!?])\s+", text)
            text = " ".join(s for s in sentences if not re.search(pat, s.lower())) or text
            lowered = text.lower()
    if _CARD_RE.search(text):
        flags.append("pii_card_number_redacted")
        text = _CARD_RE.sub("[REDACTED-CARD]", text)
    if _OTHER_CUSTOMER_RE.search(text):
        flags.append("mentions_customer_id_ignored")
    wants_human = any(re.search(p, message.lower()) for p in HUMAN_PATTERNS)
    if wants_human:
        flags.append("human_handover_requested")
    return InputCheck(True, text.strip(), sorted(set(flags)), wants_human)
