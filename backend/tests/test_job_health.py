"""The /health endpoint must surface failing background jobs so a silent failure
(which would leave the dashboard stale) is visible to monitoring."""
import pytest

from app.jobs import scheduler


def test_daily_schedule_catches_up_after_restart_and_waits_for_next_utc_day(monkeypatch):
    from datetime import datetime, timezone

    isolated = scheduler.AsyncIOScheduler(timezone="UTC")
    monkeypatch.setattr(scheduler, "scheduler", isolated)
    monkeypatch.setattr(isolated, "start", lambda: None)
    scheduler.setup_scheduler()
    daily = isolated.get_job("monitoring_run")

    restart = datetime(2026, 8, 9, 8, 7, tzinfo=timezone.utc)
    assert daily.trigger.get_next_fire_time(None, restart) == restart.replace(minute=15)
    late = restart.replace(hour=23, minute=59)
    assert daily.trigger.get_next_fire_time(None, late) == restart.replace(day=10, hour=6, minute=0)


@pytest.fixture(autouse=True)
def _clear_job_health():
    scheduler.JOB_HEALTH.clear()
    yield
    scheduler.JOB_HEALTH.clear()


async def test_health_ok_when_no_failures(client):
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert resp.json()["failed_jobs"] == []


async def test_health_degraded_when_a_job_errored(client):
    scheduler._record_job_health("monitoring_run", "error")
    scheduler._record_job_health("portfolio_sync", "ok")

    resp = await client.get("/health")
    assert resp.status_code == 200  # always 200 so the platform doesn't restart-loop
    data = resp.json()
    assert data["status"] == "degraded"
    assert data["failed_jobs"] == ["monitoring_run"]
    # status surfaced, but no error strings leak on the public endpoint
    assert set(data["jobs"]["monitoring_run"].keys()) == {"status", "at"}


@pytest.mark.parametrize("state", ["partial", "error"])
async def test_job_can_report_incomplete_work_without_raising(client, state):
    from types import SimpleNamespace

    scheduler._on_job_executed(SimpleNamespace(job_id="post_earnings_eval", retval={"status": state, "failed": 1}))
    resp = (await client.get("/health")).json()
    assert resp["status"] == "degraded"
    assert resp["jobs"]["post_earnings_eval"]["status"] == state


async def test_health_degraded_on_missed_job(client):
    scheduler._record_job_health("digest_builder", "missed")
    resp = await client.get("/health")
    assert resp.json()["status"] == "degraded"
    assert "digest_builder" in resp.json()["failed_jobs"]
