from unittest.mock import Mock

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def test_waitlist_manifesto_link_points_to_existing_public_page():
    from app.routes.waitlist import MANIFESTO_URL

    assert MANIFESTO_URL == "https://penkeep.io/blog"


@pytest.mark.asyncio
async def test_waitlist_reports_database_failure_instead_of_false_success(client, monkeypatch):
    from app.routes import waitlist

    class FailingSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def execute(self, _statement, _params):
            raise RuntimeError("database unavailable")

        async def commit(self):
            raise AssertionError("commit should not run after execute fails")

    monkeypatch.setattr(waitlist, "async_session", lambda: FailingSession())

    response = await client.post("/api/waitlist", json={"email": "person@example.com"})

    assert response.status_code == 503
    assert response.json()["detail"] == "Waitlist is temporarily unavailable. Please try again."


async def test_public_notifications_do_not_undo_saved_requests(client, monkeypatch, caplog):
    from app.routes import presale, waitlist
    from app.services import email

    # These three raw-SQL tables are not part of the ORM test fixture.
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine)
    monkeypatch.setattr(waitlist, "async_session", sessions)
    monkeypatch.setattr(presale, "async_session", sessions)
    monkeypatch.setattr(presale.settings, "founding_seats_total", 5)
    monkeypatch.setattr(email.settings, "resend_api_key", "test-only")
    address = "reader@example.com"
    send = Mock(side_effect=RuntimeError(f"provider rejected {address}"))
    monkeypatch.setattr(email.resend.Emails, "send", send)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE waitlist_entries (email PRIMARY KEY, joined_at)"))
            await conn.execute(text("CREATE TABLE founding_reservations (email PRIMARY KEY, tier, created_at)"))
            await conn.execute(text("CREATE TABLE founding_orders (stripe_session_id PRIMARY KEY, status, paid_at)"))
            await conn.execute(text("INSERT INTO founding_orders VALUES ('test-session', 'pending', NULL)"))

        for _ in range(2):
            joined = await client.post("/api/waitlist", json={"email": address})
            assert joined.status_code == 201 and joined.json() == {"ok": True}
        reserved = await client.post("/api/presale/reserve", json={"email": address, "tier": "annual"})
        assert reserved.status_code == 201 and reserved.json() == {"reserved": True}
        for _ in range(2):
            await presale._mark_paid("test-session", address, "annual")

        async with sessions() as db:
            assert await db.scalar(text("SELECT email FROM waitlist_entries")) == address
            assert await db.scalar(text("SELECT email FROM founding_reservations")) == address
            assert await db.scalar(text("SELECT status FROM founding_orders")) == "paid"
        assert [call.args[0]["to"] for call in send.call_args_list] == [[address]] * 3
        assert address not in caplog.text
    finally:
        await engine.dispose()
