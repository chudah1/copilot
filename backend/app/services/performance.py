"""Small, process-local samples. Never store raw paths, SQL, parameters or bodies."""
import logging
import math
import time
from collections import defaultdict, deque
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import Engine, event, func, select

from app.models import BackgroundWork, EmailOutbox

logger = logging.getLogger(__name__)
_STARTED = datetime.now(timezone.utc)
_WINDOW = 256


def configure_telemetry_logging():
    # Provider request URLs may contain credentials or private queries.
    logging.basicConfig(level=logging.WARNING)
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
    for name in (__name__, "app.services.model_usage"):
        logging.getLogger(name).setLevel(logging.INFO)


@dataclass
class _Counts:
    statements: int = 0
    reads: int = 0


_current: ContextVar[_Counts | None] = ContextVar("penkeep_performance", default=None)
_samples = defaultdict(lambda: deque(maxlen=_WINDOW))


@event.listens_for(Engine, "before_cursor_execute")
def _count(conn, cursor, statement, parameters, context, executemany):
    counts = _current.get()
    if counts is not None:
        counts.statements += 1
        if statement.lstrip().startswith(("SELECT", "WITH")):
            counts.reads += 1


def _record(operation, started, counts, failed):
    ms = round((time.perf_counter() - started) * 1000, 2)
    _samples[operation].append((ms, counts.reads, counts.statements, failed))
    if failed or ms >= 1000 or operation.startswith("job:"):
        logger.info("performance operation=%s ms=%s reads=%s statements=%s failed=%s",
                    operation, ms, counts.reads, counts.statements, failed)


class PerformanceMiddleware:
    """Stop at the final response body, before Starlette runs background tasks."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        counts = _Counts()
        token = _current.set(counts)
        started = time.perf_counter()
        status = 500
        finished = False

        def record(failed):
            # Only use FastAPI's registered route and known method names.
            route = scope.get("route")
            if getattr(route, "path", None):
                method = scope["method"]
                if method not in getattr(route, "methods", ()):
                    method = "OTHER"
                _record(f"{method} {route.path}", started, counts, failed)

        async def timed_send(message):
            nonlocal status, finished
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                finished = True
                record(status >= 500)
                _current.set(None)

        try:
            await self.app(scope, receive, timed_send)
        finally:
            _current.reset(token)
            if not finished:
                record(True)


async def measure_job(kind, dispatch):
    counts = _Counts()
    token = _current.set(counts)
    started = time.perf_counter()
    failed = True
    try:
        await dispatch
        failed = False
    finally:
        _current.reset(token)
        _record("job:" + kind, started, counts, failed)


def recent_performance():
    rows = []
    for name, samples in sorted(_samples.items()):
        elapsed, reads, statements, failed = zip(*samples)
        ordered = sorted(elapsed)
        rows.append({
            "operation": name, "calls": len(samples), "failures": sum(failed),
            "p50_ms": ordered[math.ceil(len(samples) * .50) - 1],
            "p95_ms": ordered[math.ceil(len(samples) * .95) - 1],
            "max_reads": max(reads), "max_statements": max(statements),
        })
    return rows


async def performance_report(db):
    from app.services.model_usage import usage_summary

    now = datetime.now(timezone.utc)
    due = BackgroundWork.status.in_(("pending", "running")) & (BackgroundWork.available_at <= now)
    count, oldest, running, failed = (await db.execute(select(
        func.count().filter(due), func.min(BackgroundWork.available_at).filter(due),
        func.count().filter((BackgroundWork.status == "running") & (BackgroundWork.available_at > now)),
        func.count().filter(BackgroundWork.status == "failed"),
    ))).one()
    mail_due = await db.scalar(select(func.count()).select_from(EmailOutbox).where(
        EmailOutbox.status == "pending", EmailOutbox.available_at <= now,
    ))
    return {
        "process_started_at": _STARTED, "samples_per_operation": _WINDOW,
        "performance": recent_performance(), "model_usage": usage_summary(),
        "queue": {"due": count, "running": running, "failed": failed, "emails_due": mail_due,
                  "oldest_due_seconds": int((now - oldest).total_seconds()) if oldest else 0},
    }
