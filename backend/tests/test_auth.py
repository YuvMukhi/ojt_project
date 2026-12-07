from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from tests.conftest import LocalRSAJWKSVerifier, make_auth_header


def test_health_is_public(client: TestClient):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_me_requires_bearer_token(client: TestClient):
    resp = client.get("/api/me")
    assert resp.status_code == 401


def test_me_rejects_expired_token(client: TestClient, rsa_verifier: LocalRSAJWKSVerifier):
    headers = make_auth_header(rsa_verifier, exp_offset=-60)
    resp = client.get("/api/me", headers=headers)
    assert resp.status_code == 401


def test_me_rejects_wrong_issuer(client: TestClient, rsa_verifier: LocalRSAJWKSVerifier):
    headers = make_auth_header(rsa_verifier, iss="https://evil.example.com")
    resp = client.get("/api/me", headers=headers)
    assert resp.status_code == 401


def test_me_rejects_wrong_signature(client: TestClient, rsa_verifier: LocalRSAJWKSVerifier):
    import time

    rogue_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    bad_token = rsa_verifier.issue_token(
        {
            "sub": "demo-admin",
            "email": "admin@insightforge.local",
            "emailVerified": True,
            "iss": "http://localhost:3000",
            "aud": "http://localhost:3000",
            "exp": int(time.time()) + 3600,
        },
        key=rogue_key,
    )
    resp = client.get("/api/me", headers={"Authorization": f"Bearer {bad_token}"})
    assert resp.status_code == 401


def test_me_rejects_unverified_email(client: TestClient, rsa_verifier: LocalRSAJWKSVerifier):
    headers = make_auth_header(rsa_verifier, sub="new-unverified", email="unv@example.com", email_verified=False)
    resp = client.get("/api/me", headers=headers)
    assert resp.status_code == 403
    assert "verified" in resp.json()["detail"].lower()


def test_me_provisions_default_least_privilege_profile_for_new_user(client: TestClient, rsa_verifier: LocalRSAJWKSVerifier):
    headers = make_auth_header(rsa_verifier, sub="brand-new-user-1", email="newbie@example.com", name="New User")
    resp = client.get("/api/me", headers=headers)
    assert resp.status_code == 200
    data = resp.json()
    assert data["access_profile"]["role"] == "viewer"
    assert data["access_profile"]["level"] == 3
    assert data["access_profile"]["department"] == "none"


def test_admin_endpoint_forbidden_for_non_admin(client: TestClient, rsa_verifier: LocalRSAJWKSVerifier):
    headers = make_auth_header(rsa_verifier, sub="demo-analyst", email="analyst@insightforge.local")
    resp = client.get("/api/admin/users", headers=headers)
    assert resp.status_code == 403
