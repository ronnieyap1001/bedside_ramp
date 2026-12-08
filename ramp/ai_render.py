"""Photo-realistic render of the 3D preview with Google Gemini's image model.

The browser sends a PNG screenshot of the viewer; Gemini repaints it as a photo, keeping the geometry.
The API key lives only on the server, in the GEMINI_API_KEY environment variable (Vercel → Settings →
Environment Variables; the name Google_Gemini also works). GEMINI_IMAGE_MODEL picks the model (default below). Nothing is stored.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request

from .params import RampParams

DEFAULT_MODEL = "gemini-2.5-flash-image"
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_IMAGE_BYTES = 6_000_000


class RenderError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


KEY_NAMES = ("GEMINI_API_KEY", "Google_Gemini", "GOOGLE_GEMINI")


def api_key() -> str | None:
    for name in KEY_NAMES:
        if os.environ.get(name):
            return os.environ[name].strip()
    return None


def configured() -> bool:
    return bool(api_key())


def _color_name(hex_color: str) -> str:
    return f"colour {hex_color}"


def build_prompt(p: RampParams, style: str = "") -> str:
    tread = (f"covered with grey anti-slip ribbed needle-punch carpet on the slopes and landings"
             if p.tread == "carpet" else "with bare sanded wood walking surfaces")
    bed = ""
    if p.show_bed:
        bed = (f" The bed next to it has a wooden frame and headboard in {_color_name(p.bed_frame_color)} and "
               f"bedding in {_color_name(p.bed_linen_color)}; make it a real, softly made bed with a mattress, "
               f"duvet and pillows.")
    return (
        "Turn this 3D CAD preview into a realistic interior photograph. Keep the camera angle, framing, and the "
        "exact shape, size, position and number of every object; do not add, remove, move or resize anything "
        "on the ramp. "
        f"The object is a modular wooden dog ramp made of solid {p.species} boards, finished with "
        f"{p.finish.lower()}, {tread}. It is made of separate blocks standing on small rubber feet; keep the "
        f"hand-hold slots and side openings as they are.{bed} "
        "Place it in a bright, tidy bedroom with a light wooden floor, a plain wall, soft natural daylight from a "
        "window, gentle shadows and a shallow depth of field. Photographic, 35 mm lens, no text, no people, "
        "no animals, no CAD grid lines."
        + (f" Extra direction: {style.strip()[:300]}" if style and style.strip() else "")
    )


def render(image_png_b64: str, p: RampParams, style: str = "", timeout: float = 120) -> dict:
    key = api_key()
    if not key:
        raise RenderError(503, "AI rendering is not set up yet: add a GEMINI_API_KEY environment variable in "
                               "Vercel (Project → Settings → Environment Variables) and redeploy.")
    data = image_png_b64.split(",", 1)[1] if image_png_b64.startswith("data:") else image_png_b64
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise RenderError(400, "The screenshot could not be read.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise RenderError(413, "The screenshot is too large.")
    model = os.environ.get("GEMINI_IMAGE_MODEL", DEFAULT_MODEL)
    body = {
        "contents": [{"parts": [
            {"text": build_prompt(p, style)},
            {"inline_data": {"mime_type": "image/png", "data": data}},
        ]}],
        "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
    }
    req = urllib.request.Request(ENDPOINT.format(model=model), data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            msg = ""
        raise RenderError(502, f"Gemini returned an error ({e.code}){': ' + msg if msg else ''}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise RenderError(504, f"Could not reach Gemini: {getattr(e, 'reason', e)}")
    return parse_response(out)


def parse_response(out: dict) -> dict:
    text = []
    for cand in out.get("candidates", []):
        for part in (cand.get("content") or {}).get("parts", []):
            blob = part.get("inlineData") or part.get("inline_data")
            if blob and blob.get("data"):
                mime = blob.get("mimeType") or blob.get("mime_type") or "image/png"
                return {"image": f"data:{mime};base64,{blob['data']}", "note": " ".join(text).strip()}
            if part.get("text"):
                text.append(part["text"])
    reason = (out.get("promptFeedback") or {}).get("blockReason") or " ".join(text).strip()
    raise RenderError(502, "Gemini did not return an image" + (f" ({reason})." if reason else "."))
