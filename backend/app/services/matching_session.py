"""Short-lived model results for one holding, shared only by its matching passes."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class MatchingSession:
    vectors: dict[str, list[float]] = field(default_factory=dict)
    judgments: dict[tuple[str, str, str, str], float] = field(default_factory=dict)


current_session: ContextVar[MatchingSession | None] = ContextVar("matching_session", default=None)


@contextmanager
def matching_session():
    token = current_session.set(MatchingSession())
    try:
        yield
    finally:
        current_session.reset(token)
