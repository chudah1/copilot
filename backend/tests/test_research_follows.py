from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select

from app.models.holding import Holding
from app.models.research_follow import ResearchFollow
from app.models.thesis import Thesis
from app.models.user import User
from app.services.auth import create_access_token
from app.services.following_email import render_following
from app.services.research_follows import refresh_follows
from tests.test_quarterly_research import payload

URL = "/api/research/following"


async def assert_check_failed(client, headers, original):
    [current] = (await client.get(URL, headers=headers)).json()
    assert current["failed_at"] and current["failed_at"] >= original["checked_at"]
    assert {**current, "failed_at": None} == original


async def test_follow_stays_with_original_issuer_when_ticker_is_reused(
    client, auth_headers, db, test_user, job_session_factory,
):
    test_user.preferences = {"following_alerts": True}
    await db.commit()
    facts = payload()
    with (patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=("1", facts))) as load,
          patch("app.services.research_follows.async_session", job_session_factory),
          patch("app.services.research_follows.send_following_alert", AsyncMock(return_value=True)) as send):
        original = (await client.post(URL, headers=auth_headers, json={"ticker": "TEST"})).json()
        # Identical name, ticker, figures and dates. Only the SEC issuer has changed.
        load.return_value = ("2", facts)
        await refresh_follows()
        await assert_check_failed(client, auth_headers, original)
        facts["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"]["units"]["USD"][3]["val"] += 10
        await refresh_follows()
        send.assert_not_awaited()
        await assert_check_failed(client, auth_headers, original)

        load.return_value = ("0000000001", {**facts, "cik": 1})
        await refresh_follows()
        send.assert_awaited_once()
        [recovered] = (await client.get(URL, headers=auth_headers)).json()
        assert recovered["latest"] != original["latest"] and recovered["failed_at"] is None


async def test_follow_rejects_inconsistent_facts(client, auth_headers):
    with patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=("1", {**payload(), "cik": 2}))):
        assert (await client.post(URL, headers=auth_headers, json={"ticker": "TEST"})).status_code == 409
    assert (await client.get(URL, headers=auth_headers)).json() == []


async def test_legacy_follow_never_presents_or_reviews_a_different_issuer(client, auth_headers, db, test_user):
    with patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=("1", payload()))):
        original = (await client.post(URL, headers=auth_headers, json={"ticker": "TEST"})).json()
    row = await db.get(ResearchFollow, (test_user.id, "TEST"))
    first = row.latest[0]
    other_source = {**first["sources"][0], "url": first["sources"][0]["url"].replace("/data/1/", "/data/2/")}
    row.latest = [{**first, "value": 789, "sources": [*first["sources"], other_source]}, *row.latest[1:]]
    await db.commit()
    assert not any((await client.get(URL, headers=auth_headers)).json()[0]["latest"])
    updated, _, digest = render_following([row])
    assert updated == [] and "789" not in digest and "/data/2/" not in digest
    result = await client.post(URL + "/TEST/review", headers=auth_headers, json={"checked_at": original["checked_at"]})
    assert result.status_code == 409
    await db.refresh(row)
    assert row.reviewed == original["reviewed"]


async def test_question_edit_cannot_repin_an_existing_ticker(client, auth_headers):
    with patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=("1", payload()))):
        original = (await client.post(URL, headers=auth_headers, json={"ticker": "TEST"})).json()
    q = original["questions"][0]
    q2 = {**q, "sources": [{**s, "url": s["url"].replace("/data/1/", "/data/2/")} for s in q["sources"]]}
    body = {"ticker": "TEST", "research": {"ticker": "TEST", "questions": [q2]}}
    with patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=("2", payload()))):
        assert (await client.post(URL, headers=auth_headers, json=body)).status_code == 409
        assert (await client.put(URL + "/TEST", headers=auth_headers, json=body)).status_code == 409
    assert (await client.get(URL, headers=auth_headers)).json() == [original]


async def test_no_position_or_thesis_required(client, auth_headers, db, job_session_factory):
    assert (await client.get(URL)).status_code == 403
    other = User(email="another@example.com", password_hash="unused")
    db.add(other)
    await db.commit()
    other_headers = {"Authorization": "Bearer " + create_access_token(str(other.id))}
    with (patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=("1", payload()))) as load,
          patch("app.services.research_follows.async_session", job_session_factory)):
        result = await client.post(URL, headers=auth_headers, json={"ticker": "TEST"})
        assert result.status_code == 200, result.text
        row = result.json()
        assert row["reviewed"] == row["questions"] == row["latest"]
        assert 1 <= len(row["questions"]) <= 3
        duplicate = await client.post(URL, headers=auth_headers, json={"ticker": "TEST"})
        assert duplicate.json() == row
        load.assert_awaited_once()
        assert (await client.get(URL, headers=other_headers)).json() == []
        assert (await client.delete(URL + "/TEST", headers=other_headers)).status_code == 204
        assert (await client.get(URL, headers=auth_headers)).json() == [row]
        await client.post(URL, headers=other_headers, json={"ticker": "TEST"})
        load.reset_mock()
        await refresh_follows()
        load.assert_awaited_once_with("TEST")
        latest = (await client.get(URL, headers=auth_headers)).json()[0]
        load.side_effect = TimeoutError()
        with pytest.raises(RuntimeError):
            await refresh_follows()
        await assert_check_failed(client, auth_headers, latest)
        load.side_effect = None
        await refresh_follows()
        [recovered] = (await client.get(URL, headers=auth_headers)).json()
        assert recovered["failed_at"] is None and recovered["checked_at"] > latest["checked_at"]
    assert await db.scalar(select(Holding.id)) is None
    assert await db.scalar(select(Thesis.id)) is None
    assert (await client.delete(URL + "/TEST", headers=auth_headers)).status_code == 204
    assert (await client.get(URL, headers=auth_headers)).json() == []
    assert len((await client.get(URL, headers=other_headers)).json()) == 1


async def test_historical_question_comparison_and_review(client, auth_headers):
    facts = ("1", payload())
    with patch("app.routes.research.get_company_facts", AsyncMock(return_value=facts)):
        report = (await client.get("/api/research/companies/TEST?period=quarterly&as_of=2024-11-02")).json()
    metric = next(m for m in report["metrics"] if m["key"] == "revenue")
    question = {**metric, "question": "Are sales still growing?", "as_of": report["as_of"],
                "period": report["period"], "period_end": report["period_end"]}
    body = {"ticker": "TEST", "research": {"ticker": "TEST", "questions": [question]}}
    with patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=facts)):
        result = await client.post(URL, headers=auth_headers, json=body)
        row = result.json()
        assert row["reviewed"][0]["value"] == 120
        assert row["latest"][0]["value"] == 140
        assert row["latest"][0]["period"] == "quarterly"
        assert row["latest"][0]["question"] == question["question"]
        review = URL + "/TEST/review"
        assert (await client.post(review, headers=auth_headers, json={"checked_at": "2020-01-01T00:00:00Z"})).status_code == 409
        updated = await client.post(review, headers=auth_headers, json={"checked_at": row["checked_at"]})
        assert updated.json()["questions"] == row["questions"]
        assert updated.json()["reviewed"] == row["latest"]
        question["value"] = 0
        assert (await client.put(URL + "/TEST", headers=auth_headers, json=body)).status_code == 409
        question["value"] = 120
        question["question"] = "Can sales stay above 120?"
        changed = await client.put(URL + "/TEST", headers=auth_headers, json=body)
        assert changed.json()["questions"][0]["question"] == question["question"]


async def test_follow_rejects_bad_or_unavailable_data(client, auth_headers):
    with patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=None)):
        assert (await client.post(URL, headers=auth_headers, json={"ticker": "TEST"})).status_code == 422
        assert (await client.post(URL, headers=auth_headers, json={"ticker": "../TEST"})).status_code == 422
    assert (await client.get(URL, headers=auth_headers)).json() == []


async def test_anonymous_timing(client):
    assert (await client.post("/api/research/timing", json={"stage": "report", "elapsed_ms": 5000})).status_code == 204
    assert (await client.post("/api/research/timing", json={"stage": "bogus", "elapsed_ms": -1})).status_code == 422
