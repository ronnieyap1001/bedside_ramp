from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_schema_and_preview():
    s = client.get("/api/schema").json()
    assert s["defaults"]["height"] == 600
    props = s["schema"]["properties"]
    assert {"side_thickness", "deck_thickness", "panel_thickness"} <= set(props)
    assert "Paulownia" in props["species"]["enum"] and props["tread"]["enum"] == ["carpet", "none"]
    r = client.post("/api/preview", json={"width": 500, "side_thickness": 20})
    assert r.status_code == 200
    data = r.json()
    assert any(k["label"] == "Walkway width" and k["value"] == "460 mm" for k in data["kpis"])
    assert any(k["label"] == "Total weight" for k in data["kpis"])
    assert len(data["meshes"]) > 18
    assert len(r.content) < 2_000_000                     # keep previews light


def test_preview_rejects_bad_design():
    r = client.post("/api/preview", json={"front_length": 300, "front_flat": 0, "lower_height": 600, "height": 900})
    assert r.status_code == 400
    assert r.json()["errors"]


def test_preview_rejects_out_of_range_thickness():
    assert client.post("/api/preview", json={"side_thickness": 5}).status_code == 422
    assert client.post("/api/preview", json={"deck_thickness": 40}).status_code == 422
