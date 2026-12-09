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


MAX_DIRECTION = 600
MAX_REFERENCES = 3
MAX_TOTAL_BYTES = 3_200_000      # all images together; Vercel caps a request body at 4.5 MB (base64 adds 1/3)
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")

# What each kind of reference photo is for. The prompt names every image by number, so the user can also
# refer to "image 2" in the direction text.
REFERENCE_ROLES = {
    "room": ("ROOM reference: use this room as the setting. Match its floor, walls, furniture, colours and "
             "light, as if the ramp had been photographed in this room. Ignore the camera angle of this photo."),
    "style": ("STYLE reference: match the photographic look of this image (lighting, mood, colour grading, "
              "contrast, depth of field). Do not copy its contents."),
    "material": ("MATERIAL reference: make the ramp's wood and fabric look like the materials shown here "
                 "(colour, grain, sheen, texture). Do not change the ramp's shape."),
    "other": "GENERAL reference: use it as the direction text says; otherwise take loose inspiration from it.",
}


def _scene_defaults(p: RampParams, has_room_ref: bool) -> list[str]:
    out = []
    if p.show_bed:
        out.append(f"The bed has a wooden frame and headboard in {_color_name(p.bed_frame_color)} and bedding "
                   f"in {_color_name(p.bed_linen_color)}; make it a real, softly made bed with a mattress, "
                   "duvet and pillows.")
    if not has_room_ref:
        out.append("A bright, tidy bedroom with a light wooden floor and a plain wall.")
    out.append("Soft natural daylight from a window, gentle shadows, shallow depth of field, 35 mm lens.")
    out.append("No people and no animals in the picture.")
    return out


def build_prompt(p: RampParams, style: str = "", roles: list[str] | None = None) -> str:
    """The instruction text. The user's direction is put first and marked as overriding every scene default;
    only the ramp's geometry is fixed. (Before, the direction was a short tail after a long list of fixed
    scene rules such as 'bright bedroom, light wooden floor, no animals', so the model mostly ignored it.)"""
    roles = roles or []
    direction = (style or "").strip()[:MAX_DIRECTION]
    tread = ("grey anti-slip ribbed needle-punch carpet on the slopes and landings"
             if p.tread == "carpet" else "bare sanded wood walking surfaces")
    ramp = (f"The product is a modular wooden dog ramp made of solid {p.species} boards, finished with "
            f"{p.finish.lower()}, with {tread}. It is made of separate blocks standing on small rubber feet, "
            "with hand-hold slots and side openings.")
    lines = ["TASK: Turn image 1 (a 3D CAD preview) into a realistic, high-quality interior photograph."]
    if direction:
        lines += ["",
                  "USER DIRECTION (highest priority: follow it exactly and visibly; it overrides every scene "
                  "default below, including the room, floor, walls, lighting, time of day, bed, props, "
                  "people and animals):",
                  direction]
    if roles:
        lines += ["", "REFERENCE IMAGES (images 2 onward) and how to use each:"]
        lines += [f"- Image {i + 2}: {REFERENCE_ROLES.get(r, REFERENCE_ROLES['other'])}" for i, r in enumerate(roles)]
    lines += ["",
              "FIXED, never change: the camera angle and framing of image 1, and the ramp itself: its exact "
              "shape, size, position, proportions and the number and arrangement of its blocks, slopes, "
              "landings, slots and openings. Do not add, remove, move or resize any part of the ramp. "
              "Everything around the ramp may change as directed. No text, labels, watermarks or CAD grid lines.",
              ramp,
              "",
              "SCENE DEFAULTS (use only where the user direction and reference images do not say otherwise):"]
    lines += [f"- {d}" for d in _scene_defaults(p, "room" in roles)]
    if direction:
        lines += ["", f"Reminder, the user's direction comes first: {direction}"]
    return "\n".join(lines)


def _decode(image_b64: str, what: str) -> tuple[str, str, int]:
    """Returns (mime, base64 data, decoded size) for a data: URL or bare base64 PNG."""
    mime = "image/png"
    data = image_b64
    if image_b64.startswith("data:"):
        head, _, data = image_b64.partition(",")
        mime = head[5:].split(";")[0] or "image/png"
    if mime not in IMAGE_TYPES:
        raise RenderError(400, f"The {what} must be a PNG, JPEG or WebP image.")
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise RenderError(400, f"The {what} could not be read.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise RenderError(413, f"The {what} is too large.")
    return mime, data, len(raw)


def build_body(image_b64: str, p: RampParams, style: str = "", references: list[dict] | None = None) -> dict:
    references = list(references or [])
    if len(references) > MAX_REFERENCES:
        raise RenderError(400, f"Use at most {MAX_REFERENCES} reference images.")
    mime, data, total = _decode(image_b64, "screenshot")
    # each image is introduced by a short label so the model knows which is which
    parts = [{"text": "Image 1: the 3D CAD preview of the ramp (the geometry to keep)."},
             {"inline_data": {"mime_type": mime, "data": data}}]
    roles = []
    for i, ref in enumerate(references):
        role = ref.get("role") if ref.get("role") in REFERENCE_ROLES else "other"
        rmime, rdata, size = _decode(str(ref.get("image", "")), f"reference image {i + 1}")
        total += size
        roles.append(role)
        parts += [{"text": f"Image {i + 2}: {role} reference photo."},
                  {"inline_data": {"mime_type": rmime, "data": rdata}}]
    if total > MAX_TOTAL_BYTES:
        raise RenderError(413, "The images are too large together; use fewer or smaller reference images.")
    parts.append({"text": build_prompt(p, style, roles)})
    return {"contents": [{"parts": parts}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]}}


def render(image_png_b64: str, p: RampParams, style: str = "", references: list[dict] | None = None,
           timeout: float = 120) -> dict:
    key = api_key()
    if not key:
        raise RenderError(503, "AI rendering is not set up yet: add a GEMINI_API_KEY environment variable in "
                               "Vercel (Project → Settings → Environment Variables) and redeploy.")
    body = build_body(image_png_b64, p, style, references)
    model = os.environ.get("GEMINI_IMAGE_MODEL", DEFAULT_MODEL)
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
