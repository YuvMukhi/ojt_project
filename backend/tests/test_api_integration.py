from fastapi.testclient import TestClient

from tests.conftest import LocalRSAJWKSVerifier, make_auth_header


def test_viewer_chat_query_on_business_data_is_blocked_and_audited(
    client: TestClient,
    rsa_verifier: LocalRSAJWKSVerifier,
):
    viewer_headers = make_auth_header(rsa_verifier, sub="demo-viewer", email="viewer@insightforge.local")
    resp = client.post("/api/chat/query", json={"question": "What is our attrition rate?"}, headers=viewer_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "blocked"
    assert "viewer" in body["block_reason"].lower()

    # Admin sees the blocked query in audit logs
    admin_headers = make_auth_header(rsa_verifier, sub="demo-admin", email="admin@insightforge.local")
    audit_resp = client.get("/api/admin/audit?status=blocked", headers=admin_headers)
    assert audit_resp.status_code == 200
    logs = audit_resp.json()
    assert any(log["user_id"] == "demo-viewer" and log["status"] == "blocked" for log in logs)


def test_admin_can_upgrade_viewer_and_list_policies_metrics(
    client: TestClient,
    rsa_verifier: LocalRSAJWKSVerifier,
):
    admin_headers = make_auth_header(rsa_verifier, sub="demo-admin", email="admin@insightforge.local")
    patch_resp = client.patch(
        "/api/admin/users/demo-viewer",
        json={"role": "analyst", "level": 2, "department": "talent"},
        headers=admin_headers,
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["role"] == "analyst"
    assert patch_resp.json()["department"] == "talent"

    pol_resp = client.get("/api/admin/policies", headers=admin_headers)
    assert pol_resp.status_code == 200
    assert len(pol_resp.json()) >= 5

    met_resp = client.get("/api/admin/metrics", headers=admin_headers)
    assert met_resp.status_code == 200
    assert len(met_resp.json()) >= 10


def test_file_upload_list_delete_endpoints(
    client: TestClient,
    rsa_verifier: LocalRSAJWKSVerifier,
):
    headers = make_auth_header(rsa_verifier, sub="demo-viewer", email="viewer@insightforge.local")
    up = client.post(
        "/api/files",
        files={"file": ("quarterly.csv", b"region,revenue\nUS,1200\nEU,900\n", "text/csv")},
        headers=headers,
    )
    assert up.status_code == 201
    file_id = up.json()["id"]

    listed = client.get("/api/files", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()) == 1

    deleted = client.delete(f"/api/files/{file_id}", headers=headers)
    assert deleted.status_code == 204
