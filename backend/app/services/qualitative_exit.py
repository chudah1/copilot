"""Reasons to ask for a human reading of a claimed qualitative exit."""
import re

from app.services.condition_verification import _terms

_PRIVATE = re.compile(
    r"\b(?:i (?:\w+ ){0,2}(?:feel|felt|feeling)|(?:feel(?:s|ing)?|felt|seem(?:s|ed)?|look(?:s|ed)?)\b"
    r"[^.,;]*\bto me|(?:strikes?|struck) me as|my (?:gut|personal (?:connection|opinion)))\b"
)
_LOSS = re.compile(
    r"\b(?:remov(?:al|e[sd]?)|los(?:e[sd]?|ing|s)|lost|withdraw(?:al|n)|revok(?:e[sd]?|ing)|"
    r"revocation|no longer|stop(?:s|ped)?|cease[sd]?)\b"
)
_CONTINUES = re.compile(r"\b(?:remains?|still|continue[sd]? to|retains?)\b")
_CLAUSE = re.compile(r"[.,;:!?]|\b(?:but|while|although|whereas|and|even if|regardless of)\b")


def _retained(exit_text: str, event: str) -> bool:
    loss = _LOSS.search(exit_text)
    if not loss:
        return False
    # A different right, market or side business can survive a genuine loss.
    # Require two shared terms about the retained object, not the issuer.
    subject = _terms(_CLAUSE.split(exit_text[loss.end():], maxsplit=1)[0])
    for clause in _CLAUSE.split(event):
        active = _CONTINUES.search(clause)
        if not active or re.search(r"\b(?:not|never|no longer)\b|n['’]t\b", clause):
            continue
        retained = _terms(clause[active.end():]) - {"its", "their", "our"}
        if len(retained) >= 2 and retained <= subject:
            return True
    return False


def requires_review(cited: dict[str, str], event: str) -> bool:
    """A public source cannot establish a change in the investor's own judgement."""
    exits = [text.lower() for key, text in cited.items() if key.startswith("break")]
    return any(_PRIVATE.search(text) or _retained(text, event.lower()) for text in exits)
