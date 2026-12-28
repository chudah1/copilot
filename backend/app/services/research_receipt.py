"""Keep the evidence behind a dated answer intact across anonymous browsing and sign-in."""
import hmac
import json

from app.config import settings
from app.schemas.research_idea import ResearchIdea


def _signature(answer: ResearchIdea) -> str:
    data = answer.model_dump(exclude={"receipt"}, exclude_none=True)
    payload = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
    return hmac.digest(settings.jwt_secret.encode(), b"penkeep:research:v1:" + payload, "sha256").hex()


def with_receipt(answer: ResearchIdea) -> ResearchIdea:
    if not answer.sources:
        return answer
    return answer.model_copy(update={"receipt": _signature(answer)})


def valid_receipt(answer: ResearchIdea) -> bool:
    return not answer.sources or hmac.compare_digest(answer.receipt or "", _signature(answer))
