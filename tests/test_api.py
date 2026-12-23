from fastapi.testclient import TestClient

from triage.api import app

c = TestClient(app, base_url="http://127.0.0.1:8770")
QUOTA = "Error code: 429 - {'error': {'message': 'You exceeded your current quota', 'type': 'insufficient_quota'}}"


def test_triage_endpoint_and_ui():
    r = c.post("/api/triage", json={"text": QUOTA})
    assert r.status_code == 200 and r.json()["out"]["category"] == "quota.insufficient"
    assert c.get("/").status_code == 200 and len(c.get("/api/samples").json()) >= 5


def test_refuses_foreign_host_cross_origin_and_non_json():
    assert c.get("/", headers={"Host": "evil.example"}).status_code == 403
    assert c.post("/api/triage", json={"text": "x"}, headers={"Origin": "https://evil.example"}).status_code == 403
    assert c.post("/api/triage", content="text=x", headers={"Content-Type": "text/plain"}).status_code == 415
    assert c.post("/api/triage", json={"text": ""}).status_code == 422
