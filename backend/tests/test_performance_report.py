import json
from datetime import datetime, timedelta, timezone

from app.config import settings
from app.services import background_work

PATH = "/api/monitoring/performance"
TOKEN = {"X-Metrics-Token": "test-only"}


def test_telemetry_does_not_enable_provider_url_logging(monkeypatch, caplog):
    import logging
    from app.services.performance import configure_telemetry_logging

    for name in ("httpx", "httpcore", "app.services.performance", "app.services.model_usage"):
        monkeypatch.setattr(logging.getLogger(name), "level", logging.NOTSET)
    with caplog.at_level(logging.INFO):
        configure_telemetry_logging()
        logging.getLogger("httpx").info("provider-key-in-url")
        logging.getLogger("app.services.model_usage").info("usage captured")
    assert "provider-key-in-url" not in caplog.text
    assert "usage captured" in caplog.text


async def test_report_is_gated_and_uses_route_templates(client, test_user, db, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "metrics_token", "")
    assert (await client.get(PATH, headers=TOKEN)).status_code == 404
    monkeypatch.setattr(settings, "metrics_token", "test-only")
    assert (await client.get(PATH)).status_code == 403
    await client.get("/api/dashboard/overview?private=never-report-me", headers=auth_headers)
    await client.get("/api/portfolio/holdings/not-a-real-private-id", headers=auth_headers)
    await client.get("/unknown/trade/never-report-me")
    row = await background_work.enqueue_work(db, None, "first_pulse", user_id=test_user.id)
    row.available_at = datetime.now(timezone.utc) - timedelta(minutes=30)
    await db.commit()
    response = await client.get(PATH, headers=TOKEN)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    report = response.json()
    overview = next(r for r in report["performance"] if r["operation"] == "GET /api/dashboard/overview")
    assert overview["calls"] and overview["p95_ms"] >= 0 and overview["max_reads"] > 0
    assert report["queue"]["due"] == 1 and report["queue"]["oldest_due_seconds"] >= 1799
    assert isinstance(report["model_usage"], list)
    for secret in ("never-report-me", "not-a-real-private-id", str(test_user.id), test_user.email, "test-only"):
        assert secret not in json.dumps(report)
