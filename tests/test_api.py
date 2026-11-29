from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_schema_and_preview():
    s = client.get("/api/schema").json()
    assert s["defaults"]["length"] == 1500
    r = client.post("/api/preview", json={"width": 300})
    assert r.status_code == 200
    data = r.json()
    assert data["derived"]["walkway"] == 260
    assert len(data["meshes"]) > 6


def test_preview_rejects_bad_design():
    r = client.post("/api/preview", json={"length": 900, "height": 1000})
    assert r.status_code == 400
    assert r.json()["errors"]
