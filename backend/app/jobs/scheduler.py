import logging

from apscheduler.events import EVENT_JOB_ERROR, EVENT_JOB_EXECUTED, EVENT_JOB_MISSED
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.jobs.portfolio_sync import run_portfolio_sync
from app.jobs.monitoring_run import enqueue_daily_monitoring
from app.services.background_work import drain_work, purge_old_work
from app.jobs.digest_builder import run_digest_builder
from app.services.digest_schedule import DIGEST_HOUR_UTC
from app.services.email_outbox import retry_pending_emails
from app.jobs.quarterly_review_prep import run_quarterly_review_prep
from app.jobs.earnings_refresh import run_earnings_refresh
from app.jobs.post_earnings_eval import run_post_earnings_evaluation
from app.jobs.onboarding_drip import run_onboarding_drip
from app.jobs.reengagement import run_reengagement
from app.jobs.signal_label_refresh import run_signal_label_refresh
from app.jobs.edgar_watch import run_edgar_watch
from app.jobs.monitoring_soak_report import run_monitoring_soak_report
from app.services.decision_resolution import run_decision_resolution
from app.services.research_follows import refresh_follows
from app.services.activation import purge_activations

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone="UTC")


from datetime import datetime, timezone

# Last-run health per background job, surfaced via /health so a failed job is
# visible to monitoring instead of silently leaving the dashboard stale. We keep
# status + timestamp only here (no error strings — /health is public); the error
# detail goes to the logs and Sentry.
JOB_HEALTH: dict[str, dict] = {}


def _record_job_health(job_id: str, status: str) -> None:
    JOB_HEALTH[job_id] = {"status": status, "at": datetime.now(timezone.utc).isoformat()}


def _on_job_executed(event):
    state = event.retval.get("status") if isinstance(event.retval, dict) else None
    status = state if state in ("partial", "error") else "ok"
    logger.info("Job %s completed (%s)", event.job_id, status)
    _record_job_health(event.job_id, status)


def _on_job_error(event):
    logger.error("Job %s raised an exception: %s", event.job_id, event.exception, exc_info=event.traceback)
    _record_job_health(event.job_id, "error")
    try:  # best-effort alerting if Sentry is configured; never fail the listener
        import sentry_sdk

        sentry_sdk.capture_exception(event.exception)
    except Exception:
        pass


def _on_job_missed(event):
    logger.warning("Job %s missed its scheduled run time", event.job_id)
    _record_job_health(event.job_id, "missed")


def setup_scheduler():
    scheduler.add_job(drain_work, "interval", seconds=15, id="background_work", max_instances=1, coalesce=True)
    scheduler.add_job(purge_old_work, "cron", hour=3, minute=15, id="purge_old_work")
    scheduler.add_job(retry_pending_emails, "interval", minutes=5, id="email_outbox", max_instances=1)
    scheduler.add_job(purge_activations, "cron", hour=3, minute=0, timezone="UTC", id="purge_activations")
    scheduler.add_job(run_portfolio_sync, "interval", hours=4, id="portfolio_sync")
    # A fresh scheduler cannot recover a missed 06:00 cron. Retry until the
    # day's final enqueue checkpoint; subsequent ticks read just that marker.
    scheduler.add_job(enqueue_daily_monitoring, "cron", hour="6-23", minute="*/15", id="monitoring_run",
                      misfire_grace_time=900, coalesce=True, max_instances=1)
    scheduler.add_job(refresh_follows, "cron", hour=6, minute=30, id="research_follows", max_instances=1)
    scheduler.add_job(run_digest_builder, "cron", day_of_week="sun", hour=DIGEST_HOUR_UTC, minute=0, timezone="UTC", id="digest_builder")
    scheduler.add_job(
        run_quarterly_review_prep,
        "cron",
        month="1,4,7,10",
        day="1-7",
        day_of_week="mon",
        hour=8,
        minute=0,
        id="quarterly_review_prep",
    )
    # Earnings pipeline jobs
    scheduler.add_job(run_earnings_refresh, "cron", day_of_week="mon", hour=7, minute=0, id="earnings_refresh")
    scheduler.add_job(run_post_earnings_evaluation, "cron", hour=8, minute=0, id="post_earnings_eval")
    scheduler.add_job(run_onboarding_drip, "cron", hour=9, minute=0, id="onboarding_drip")
    scheduler.add_job(run_reengagement, "cron", hour=10, minute=0, id="reengagement")
    scheduler.add_job(run_signal_label_refresh, "cron", day_of_week="sat", hour=5, minute=0, id="signal_label_refresh")
    # Decision-mirror resolution: read back conviction calls whose bet has been tested.
    scheduler.add_job(run_decision_resolution, "cron", hour=11, minute=0, id="decision_resolution")
    # Near-real-time 8-K detection: runs hourly at :05 to avoid top-of-hour collisions.
    scheduler.add_job(run_edgar_watch, "cron", minute=5, id="edgar_watch")
    # Launch-readiness soak snapshot: aggregate recent passes/events into a persisted
    # cross-holding report twice daily without blocking the hot monitoring path.
    scheduler.add_job(run_monitoring_soak_report, "cron", hour="8,18", minute=0, id="monitoring_soak_report")

    scheduler.add_listener(_on_job_executed, EVENT_JOB_EXECUTED)
    scheduler.add_listener(_on_job_error, EVENT_JOB_ERROR)
    scheduler.add_listener(_on_job_missed, EVENT_JOB_MISSED)
    scheduler.start()
    logger.info("Scheduler started: %s", ", ".join(job.id for job in scheduler.get_jobs()))


def shutdown_scheduler():
    scheduler.shutdown()
