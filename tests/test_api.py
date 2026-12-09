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


def test_suggest_endpoint_and_bed_in_preview():
    r = client.post("/api/suggest", json={"params": {"bed_height": 550, "front_length": 1000, "front_flat": 400},
                                          "dog": "small (under 10 kg)"})
    assert r.status_code == 200
    data = r.json()
    assert data["params"]["height"] < 550 and data["notes"]
    prev = client.post("/api/preview", json={"show_bed": True}).json()
    assert prev["bed"] and all(m["material"] == "bed" for m in prev["bed"])
    assert not any(m["material"] == "bed" for m in prev["meshes"])
    assert any(m["material"] == "screw" for m in prev["meshes"])
    assert prev["fasteners"]
    g = prev["grid"]
    assert g["step"] == 50 and set(g["units"]) == {"A", "BC"} and g["placement"] == g["default"]
    assert {m["block"] for m in prev["meshes"]} == {"A", "B", "C"}


def test_moving_blocks_does_not_change_the_preview_parts():
    a = client.post("/api/preview", json={}).json()
    b = client.post("/api/preview", json={"placement": {"A": [-2000, -800, 90]}}).json()
    assert a["config_id"] == b["config_id"] and a["meshes"] == b["meshes"]
    assert b["grid"]["placement"]["A"] == [-2000, -800, 90]


PNG_1PX = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8DwHwAFBQIAX8jx0gAAAABJRU5ErkJggg==")


def test_render_needs_api_key(monkeypatch):
    for name in ("GEMINI_API_KEY", "Google_Gemini", "GOOGLE_GEMINI"):
        monkeypatch.delenv(name, raising=False)
    assert client.get("/api/schema").json()["ai_render"] is False
    r = client.post("/api/render", json={"params": {}, "image": PNG_1PX})
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["error"]


def test_render_calls_gemini(monkeypatch):
    import io
    import json

    from ramp import ai_render

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("Google_Gemini", "test-key")
    seen = {}

    def fake_urlopen(req, timeout):
        seen["url"], seen["key"] = req.full_url, req.get_header("X-goog-api-key")
        seen["body"] = json.loads(req.data)
        reply = {"candidates": [{"content": {"parts": [{"text": "here"},
                                                       {"inlineData": {"mimeType": "image/png", "data": PNG_1PX}}]}}]}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(ai_render.urllib.request, "urlopen", fake_urlopen)
    r = client.post("/api/render", json={"params": {"species": "Paulownia"}, "image": "data:image/png;base64," + PNG_1PX,
                                         "style": "evening light"})
    assert r.status_code == 200, r.text
    assert r.json()["image"] == "data:image/png;base64," + PNG_1PX
    assert seen["key"] == "test-key" and ai_render.DEFAULT_MODEL in seen["url"]
    parts = seen["body"]["contents"][0]["parts"]
    assert parts[1]["inline_data"]["data"] == PNG_1PX
    prompt = parts[-1]["text"]
    assert "Paulownia" in prompt and "evening light" in prompt
    # the user's direction comes before the defaults and is marked as overriding them
    assert prompt.index("evening light") < prompt.index("SCENE DEFAULTS")
    assert "overrides every scene default" in prompt


def test_render_sends_reference_images(monkeypatch):
    import io
    import json

    from ramp import ai_render

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    seen = {}

    def fake_urlopen(req, timeout):
        seen["body"] = json.loads(req.data)
        reply = {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": PNG_1PX}}]}}]}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(ai_render.urllib.request, "urlopen", fake_urlopen)
    refs = [{"image": "data:image/jpeg;base64," + PNG_1PX, "role": "room"},
            {"image": "data:image/png;base64," + PNG_1PX, "role": "nonsense"}]
    r = client.post("/api/render", json={"params": {}, "image": "data:image/jpeg;base64," + PNG_1PX,
                                         "style": "with a dachshund", "references": refs})
    assert r.status_code == 200, r.text
    parts = seen["body"]["contents"][0]["parts"]
    images = [p["inline_data"] for p in parts if "inline_data" in p]
    assert [i["mime_type"] for i in images] == ["image/jpeg", "image/jpeg", "image/png"]
    prompt = parts[-1]["text"]
    assert "Image 2: ROOM reference" in prompt and "Image 3: GENERAL reference" in prompt
    assert "light wooden floor" not in prompt        # a room photo replaces the default bedroom


def test_render_rejects_too_many_references(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    refs = [{"image": PNG_1PX, "role": "style"}] * 4
    r = client.post("/api/render", json={"params": {}, "image": PNG_1PX, "references": refs})
    assert r.status_code == 400 and "at most 3" in r.json()["error"]
    r = client.post("/api/render", json={"params": {}, "image": "data:image/gif;base64," + PNG_1PX})
    assert r.status_code == 400


def test_render_reports_no_image():
    import pytest

    from ramp import ai_render
    with pytest.raises(ai_render.RenderError):
        ai_render.parse_response({"promptFeedback": {"blockReason": "SAFETY"}})
