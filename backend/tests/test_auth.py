from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.limiter import limiter
from app.models.user import User
from tests.test_quarterly_research import payload


@pytest.fixture(autouse=True)
def registration_defaults(monkeypatch):
    monkeypatch.setattr(settings, "enable_public_registration", True)
    monkeypatch.setattr(limiter, "enabled", False)


async def test_register_success(client):
    response = await client.post("/api/auth/register", json={"email": "new@example.com", "password": "secure123"})
    assert response.status_code == 201
    data = response.json()
    assert "access_token" in data
    assert "refresh_token" in data


async def test_register_duplicate_email(client, test_user):
    response = await client.post("/api/auth/register", json={"email": "Test@example.com", "password": "secure123"})
    assert response.status_code == 409


async def test_register_duplicate_between_lookup_and_commit(client, test_user):
    # Simulate the preflight missing a concurrent signup; SQLite enforces uniqueness.
    with patch.object(AsyncSession, "scalar", side_effect=[None, test_user.id]):
        response = await client.post("/api/auth/register", json={"email": test_user.email, "password": "secure123"})
    assert response.status_code == 409
    assert "access_token" not in response.cookies


async def test_register_closed_when_waitlist_mode(client, monkeypatch, test_user):
    monkeypatch.setattr(settings, "enable_public_registration", False)
    response = await client.post("/api/auth/register", json={"email": "new@example.com", "password": "secure123"})
    assert response.status_code == 403
    assert "access_token" not in response.cookies
    login = await client.post("/api/auth/login", json={"email": test_user.email, "password": "testpass123"})
    assert login.status_code == 200


async def test_register_follow_and_sign_in_again(client):
    credentials = {"email": "Investor@example.com", "password": "test-only-123"}
    response = await client.post("/api/auth/register", json=credentials)
    assert response.status_code == 201
    assert {"access_token", "refresh_token"} <= set(response.cookies.keys())
    first_user = (await client.get("/api/auth/me")).json()
    with patch("app.services.research_follows.get_company_facts", AsyncMock(return_value=("1", payload()))):
        saved = await client.post("/api/research/following", json={"ticker": "TEST"})
    assert saved.status_code == 200
    await client.post("/api/auth/logout")
    assert (await client.get("/api/auth/me")).status_code == 403
    credentials["email"] = "INVESTOR@example.com"
    assert (await client.post("/api/auth/login", json=credentials)).status_code == 200
    assert (await client.get("/api/auth/me")).json() == first_user
    assert (await client.get("/api/research/following")).json() == [saved.json()]


async def test_legacy_email_spelling_only_falls_back_for_a_unique_account(client, db, test_user):
    test_user.email = "Test@example.com"
    await db.commit()
    credentials = {"email": "TEST@example.com", "password": "testpass123"}
    assert (await client.post("/api/auth/login", json=credentials)).status_code == 200
    with patch("app.routes.auth.send_password_reset_email", new_callable=AsyncMock) as send:
        await client.post("/api/auth/forgot-password", json={"email": credentials["email"]})
        assert send.await_args.args[0] == test_user.email
        db.add(User(email="test@example.com", password_hash=test_user.password_hash))
        await db.commit()
        assert (await client.post("/api/auth/login", json=credentials)).status_code == 401
        await client.post("/api/auth/forgot-password", json={"email": credentials["email"]})
        assert send.await_count == 1
    credentials["email"] = test_user.email
    assert (await client.post("/api/auth/login", json=credentials)).status_code == 200
    assert (await client.get("/api/auth/me")).json()["id"] == str(test_user.id)


async def test_login_success(client, test_user):
    response = await client.post("/api/auth/login", json={"email": "test@example.com", "password": "testpass123"})
    assert response.status_code == 200
    assert "access_token" in response.json()


async def test_login_wrong_password(client, test_user):
    response = await client.post("/api/auth/login", json={"email": "test@example.com", "password": "wrong"})
    assert response.status_code == 401


async def test_refresh_token(client, test_user):
    login = await client.post("/api/auth/login", json={"email": "test@example.com", "password": "testpass123"})
    refresh_token = login.json()["refresh_token"]
    response = await client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert response.status_code == 200
    assert "access_token" in response.json()
