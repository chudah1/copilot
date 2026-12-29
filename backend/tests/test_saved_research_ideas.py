from pathlib import Path
from uuid import uuid4

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, select, text

from app.models import Holding, MonitoringEvent, ResearchFollow, Thesis, User, UserNotification
from app.schemas.research_idea import ResearchIdea
from app.services.auth import create_access_token
from app.services.research_receipt import with_receipt

URL = "/api/research/ideas"
IDEA = {
    "question": "What if shipping costs rise?",
    "title": "Shipping costs",
    "explanation": "Rising shipping costs could squeeze retailers' margins.",
    "counterpoint": "Retailers may pass costs on to customers.",
    "mode": "guide",
    "companies": [
        {
            "ticker": "SHIP", "name": "Shipping Co", "role": "Carrier",
            "connection": "Receives freight payments.", "check": "Compare freight rates.",
        },
        {
            "ticker": "SHOP", "name": "Store Co", "role": "Retailer",
            "connection": "Pays carriers.", "check": "Read the latest margin commentary.",
        },
    ],
}


async def test_every_saved_idea_operation_requires_authentication(client):
    detail = f"{URL}/{uuid4()}"
    assert (await client.get(URL)).status_code == 403
    assert (await client.post(URL, json={"idea": IDEA})).status_code == 403
    assert (await client.get(detail)).status_code == 403
    assert (await client.delete(detail)).status_code == 403


async def test_save_preserves_first_snapshot_without_following_or_monitoring(client, auth_headers, db):
    result = await client.post(URL, headers=auth_headers, json={"idea": IDEA})
    assert result.status_code == 200, result.text
    saved = result.json()
    assert set(saved) == {"id", "created_at", "idea", "tracks"}
    assert saved["tracks"] == []
    assert saved["idea"] == IDEA
    changed = {**IDEA, "question": "  WHAT IF   shipping costs rise?  ", "title": "New title"}
    duplicate = await client.post(URL, headers=auth_headers, json={"idea": changed})
    assert duplicate.json() == saved
    new = {**IDEA, "mode": "generated", "question": "  What if shipping costs fall?  "}
    new["companies"] = [{**company, "cik": str(i)} for i, company in enumerate(IDEA["companies"], 1)]
    signed = with_receipt(ResearchIdea.model_validate(new)).model_dump(exclude_none=True)
    second = (await client.post(URL, headers=auth_headers, json={"idea": signed})).json()
    assert second["idea"]["question"] == new["question"].strip()
    listing = await client.get(URL, headers=auth_headers)
    assert listing.json() == [second, saved]
    assert "no-store" in listing.headers["cache-control"]
    detail = await client.get(f"{URL}/{saved['id']}", headers=auth_headers)
    assert detail.json() == saved
    assert "no-store" in detail.headers["cache-control"]
    for model in (Holding, ResearchFollow, Thesis, MonitoringEvent, UserNotification):
        assert await db.scalar(select(model)) is None


async def test_ideas_are_private_even_when_two_people_save_the_same_question(client, auth_headers, db):
    other = User(email="other@example.com", password_hash="unused")
    db.add(other)
    await db.commit()
    other_headers = {"Authorization": f"Bearer {create_access_token(str(other.id))}"}

    saved = (await client.post(URL, headers=auth_headers, json={"idea": IDEA})).json()
    detail = f"{URL}/{saved['id']}"
    assert (await client.get(URL, headers=other_headers)).json() == []
    assert (await client.get(detail, headers=other_headers)).status_code == 404
    assert (await client.delete(detail, headers=other_headers)).status_code == 404
    assert (await client.get(detail, headers=auth_headers)).json() == saved

    second = (await client.post(URL, headers=other_headers, json={"idea": IDEA})).json()
    assert second["id"] != saved["id"]
    assert (await client.delete(detail, headers=auth_headers)).status_code == 204
    assert (await client.get(detail, headers=auth_headers)).status_code == 404
    assert (await client.get(URL, headers=auth_headers)).json() == []
    assert (await client.get(URL, headers=other_headers)).json() == [second]


async def test_save_validates_entire_snapshot(client, auth_headers):
    first, second = IDEA["companies"]
    for invalid in (
        {"question": "  abc  "}, {"question": "x" * 501}, {"title": " "}, {"mode": "live"},
        {"companies": []}, {"companies": [first, first]}, {"mode": "generated"},
        {"companies": [first, {**second, "ticker": "../BAD"}]},
        {"companies": [first, {**second, "check": "x" * 351}]},
        {"user_id": str(uuid4())},
    ):
        result = await client.post(URL, headers=auth_headers, json={"idea": {**IDEA, **invalid}})
        assert result.status_code == 422, result.text
    assert (await client.get(URL, headers=auth_headers)).json() == []


def test_migration_removes_private_snapshots_with_their_owner(monkeypatch):
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    migration = scripts.get_revision("20261226_saved_research_ideas").module
    with create_engine("sqlite:///:memory:").begin() as conn:
        conn.execute(text("PRAGMA foreign_keys = ON"))
        conn.execute(text("CREATE TABLE users (id VARCHAR(36) PRIMARY KEY)"))
        conn.execute(text("INSERT INTO users VALUES ('owner'), ('other')"))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(conn)))
        migration.upgrade()
        migration.upgrade()
        conn.execute(text(
            "INSERT INTO saved_research_ideas (id, user_id, question_key, idea) "
            "VALUES ('1', 'owner', 'key', '{}'), ('2', 'other', 'key', '{}')"
        ))
        conn.execute(text("DELETE FROM users WHERE id = 'owner'"))
        assert conn.scalars(text("SELECT user_id FROM saved_research_ideas")).all() == ["other"]
        migration.downgrade()
        assert not inspect(conn).has_table("saved_research_ideas")
        assert conn.scalar(text("SELECT id FROM users")) == "other"
