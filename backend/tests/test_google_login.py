from unittest.mock import patch

from app.config import settings


async def test_google_session_and_restrictions(client, monkeypatch, test_user):
    challenge = "/api/auth/google/challenge"
    url = "/api/auth/google"
    credential = {"credential": "test-credential"}
    monkeypatch.setattr(settings, "google_client_id", "")
    assert (await client.post(challenge)).status_code == 404
    monkeypatch.setattr(settings, "google_client_id", "my-client")
    assert (await client.post(url, json=credential)).status_code == 400
    nonce = (await client.post(challenge)).json()["nonce"]
    claims = {"nonce": nonce, "email": test_user.email, "email_verified": True, "sub": "subject"}
    with patch("app.routes.auth.verify_oauth2_token", return_value=claims) as verify:
        assert (await client.post(url, json=credential)).status_code == 409
        assert verify.call_args.args[2] == "my-client"
        claims["email"] = "new-user@example.com"
        claims["nonce"] = "wrong"
        assert (await client.post(url, json=credential)).status_code == 400
        claims["nonce"] = nonce
        claims["email_verified"] = False
        assert (await client.post(url, json=credential)).status_code == 400
        claims["email_verified"] = True
        monkeypatch.setattr(settings, "enable_public_registration", False)
        assert (await client.post(url, json=credential)).status_code == 403
        monkeypatch.setattr(settings, "enable_public_registration", True)
        response = await client.post(url, json=credential)
        assert response.status_code == 200, response.text
        assert "access_token" in response.json() and "refresh_token" in response.cookies
        account = (await client.get("/api/auth/me")).json()
        assert account["email"] == claims["email"]
        assert (await client.post(url, json=credential)).status_code == 400
        monkeypatch.setattr(settings, "enable_public_registration", False)
        claims["nonce"] = (await client.post(challenge)).json()["nonce"]
        claims["email"] = "changed@example.com"
        assert (await client.post(url, json=credential)).status_code == 200
        assert (await client.get("/api/auth/me")).json()["id"] == account["id"]
