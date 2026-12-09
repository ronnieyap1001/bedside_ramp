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


def _fake_gemini(monkeypatch, seen, reply_data=PNG_1PX, mime="image/png"):
    import io
    import json

    from ramp import ai_render

    def fake_urlopen(req, timeout):
        seen["url"], seen["key"] = req.full_url, req.get_header("X-goog-api-key")
        seen["body"] = json.loads(req.data)
        reply = {"candidates": [{"content": {"parts": [{"text": "here"},
                                                       {"inlineData": {"mimeType": mime, "data": reply_data}}]}}]}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(ai_render.urllib.request, "urlopen", fake_urlopen)


def test_render_calls_gemini(monkeypatch):
    from ramp import ai_render

    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_IMAGE_MODEL", raising=False)
    monkeypatch.setenv("Google_Gemini", "test-key")
    seen = {}
    _fake_gemini(monkeypatch, seen)
    r = client.post("/api/render", json={"params": {"species": "Paulownia"}, "image": "data:image/png;base64," + PNG_1PX,
                                         "style": "evening light"})
    assert r.status_code == 200, r.text
    assert r.json()["image"] == "data:image/png;base64," + PNG_1PX
    assert seen["key"] == "test-key" and ai_render.DEFAULT_MODEL in seen["url"]
    parts = seen["body"]["contents"][0]["parts"]
    assert parts[0]["inline_data"]["data"] == PNG_1PX
    prompt = parts[-1]["text"]
    assert "Paulownia" in prompt and "evening light" in prompt
    # the user's direction comes before the defaults and is marked as overriding them
    assert prompt.index("evening light") < prompt.index("DEFAULTS")
    assert "overrides every default" in prompt
    assert "imageConfig" not in seen["body"]["generationConfig"]


def test_render_room_mode_puts_room_photo_first(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    seen = {}
    _fake_gemini(monkeypatch, seen)
    refs = [{"image": "data:image/webp;base64," + PNG_1PX, "role": "style"},
            {"image": "data:image/jpeg;base64," + PNG_1PX, "role": "room"}]
    r = client.post("/api/render", json={"params": {}, "image": "data:image/png;base64," + PNG_1PX, "mode": "room",
                                         "references": refs})
    assert r.status_code == 200, r.text
    parts = seen["body"]["contents"][0]["parts"]
    assert [p["inline_data"]["mime_type"] for p in parts[:-1]] == ["image/jpeg", "image/png", "image/webp"]
    prompt = parts[-1]["text"]
    assert prompt.startswith("TASK: Edit image 1") and "Image 2: a 3D CAD preview" in prompt
    assert "Image 3: a style reference" in prompt


def test_render_settings_and_custom_prompt(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    seen = {}
    _fake_gemini(monkeypatch, seen)
    r = client.post("/api/render", json={
        "params": {}, "image": PNG_1PX, "include_view": False, "mode": "generate", "prompt": "my own prompt",
        "references": [{"image": PNG_1PX, "role": "room"}], "model": "gemini-3.1-flash-image",
        "aspect_ratio": "16:9", "image_size": "2K", "temperature": 0.7, "seed": 42, "thinking": "high"})
    assert r.status_code == 200, r.text
    assert "gemini-3.1-flash-image:generateContent" in seen["url"]
    assert r.json()["model"] == "gemini-3.1-flash-image"
    parts = seen["body"]["contents"][0]["parts"]
    assert len(parts) == 2 and parts[-1]["text"] == "my own prompt"     # view left out, prompt as written
    cfg = seen["body"]["generationConfig"]
    assert cfg["imageConfig"] == {"aspectRatio": "16:9", "imageSize": "2K"}
    assert cfg["temperature"] == 0.7 and cfg["seed"] == 42 and cfg["thinkingConfig"] == {"thinkingLevel": "high"}
    for bad in ({"model": "../x"}, {"aspect_ratio": "7:3"}, {"image_size": "8K"}):
        r = client.post("/api/render", json={"params": {}, "image": PNG_1PX, **bad})
        assert r.status_code == 400, bad


def test_render_prompt_endpoint():
    r = client.post("/api/render/prompt", json={"params": {}, "style": "rainy evening", "roles": ["room", "material"],
                                                "mode": "generate"})
    assert r.status_code == 200
    d = r.json()
    assert d["images"] == ["view", "room", "material"] and "rainy evening" in d["prompt"]
    assert "brand-new" in d["prompt"] and "wooden floor, a rug" not in d["prompt"]   # room photo replaces default
    # room mode without a room photo falls back to a new photo
    d = client.post("/api/render/prompt", json={"params": {}, "mode": "room"}).json()
    assert d["mode"] == "generate"
    assert client.get("/api/schema").json()["ai_options"]["aspect_ratios"]


def test_render_rejects_bad_inputs(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    refs = [{"image": PNG_1PX, "role": "style"}] * 5
    r = client.post("/api/render", json={"params": {}, "image": PNG_1PX, "references": refs})
    assert r.status_code == 400 and "at most 4" in r.json()["error"]
    r = client.post("/api/render", json={"params": {}, "image": "data:image/gif;base64," + PNG_1PX})
    assert r.status_code == 400
    r = client.post("/api/render", json={"params": {}, "image": "", "include_view": True})
    assert r.status_code == 400


def test_big_results_are_reencoded(monkeypatch):
    import base64
    import io

    import numpy as np
    from PIL import Image

    from ramp import ai_render
    monkeypatch.setattr(ai_render, "MAX_REPLY_B64", 20_000)
    buf = io.BytesIO()
    Image.fromarray((np.random.rand(200, 200, 3) * 255).astype("uint8")).save(buf, "PNG")
    big = base64.b64encode(buf.getvalue()).decode()
    out = ai_render.parse_response({"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png",
                                                                                          "data": big}}]}}]})
    assert out["image"].startswith("data:image/jpeg;base64,") and len(out["image"]) < len(big)


def test_render_reports_no_image():
    import pytest

    from ramp import ai_render
    with pytest.raises(ai_render.RenderError):
        ai_render.parse_response({"promptFeedback": {"blockReason": "SAFETY"}})


def test_image_config_retries_in_new_shape(monkeypatch):
    """If the API rejects generationConfig.imageConfig, the call is retried with responseFormat.image."""
    import io
    import json
    import urllib.error

    from ramp import ai_render
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    calls = []

    def fake_urlopen(req, timeout):
        body = json.loads(req.data)
        calls.append(body["generationConfig"])
        if "imageConfig" in body["generationConfig"]:
            err = json.dumps({"error": {"message": 'Unknown name "imageConfig" at generation_config'}}).encode()
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(err))
        reply = {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": PNG_1PX}}]}}]}
        return io.BytesIO(json.dumps(reply).encode())

    monkeypatch.setattr(ai_render.urllib.request, "urlopen", fake_urlopen)
    r = client.post("/api/render", json={"params": {}, "image": PNG_1PX, "aspect_ratio": "4:3"})
    assert r.status_code == 200, r.text
    assert calls[1]["responseFormat"] == {"image": {"aspectRatio": "4:3"}}
