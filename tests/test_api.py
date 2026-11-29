from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_schema_and_preview():
    s = client.get("/api/schema").json()
    assert s["defaults"]["height"] == 600
    assert s["schema"]["properties"]["thickness"]["enum"] == [15, 18, 20, 22, 26]
    r = client.post("/api/preview", json={"width": 500, "thickness": 20})
    assert r.status_code == 200
    data = r.json()
    assert any(k["label"] == "Walkway width" and k["value"] == "460 mm" for k in data["kpis"])
    assert len(data["meshes"]) > 18
    assert len(r.content) < 2_000_000                     # keep previews light


def test_preview_rejects_bad_design():
    r = client.post("/api/preview", json={"front_length": 300, "front_flat": 0, "lower_height": 600, "height": 900})
    assert r.status_code == 400
    assert r.json()["errors"]


def test_preview_rejects_non_standard_thickness():
    assert client.post("/api/preview", json={"thickness": 19}).status_code == 422
