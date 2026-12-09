"""Photo-realistic pictures of the ramp with Google Gemini's image models.

Three modes:
- repaint:  repaint the 3D view as a photo, keeping its camera and the ramp's geometry exactly.
- room:     put the ramp into the user's own room photo (the photo is the base image; the 3D view only shows
            what the ramp looks like).
- generate: a brand-new photograph (free camera, real room); the 3D view and any photos are references only.

The browser can show and edit the whole prompt (/api/render/prompt) and pick the model, aspect ratio, size,
temperature, seed and which images are sent. The API key lives only on the server, in GEMINI_API_KEY (Vercel →
Settings → Environment Variables; the name Google_Gemini also works). GEMINI_IMAGE_MODEL sets the default model.
Nothing is stored.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import urllib.error
import urllib.request

from .params import RampParams

DEFAULT_MODEL = "gemini-3-pro-image"
# Shown in the model picker; any other model id can be typed in.
MODELS = [
    ("gemini-3-pro-image", "Nano Banana Pro: best realism, slower, dearer"),
    ("gemini-3.1-flash-image", "Nano Banana 2: fast, good quality"),
    ("gemini-3.1-flash-lite-image", "Nano Banana 2 Lite: fastest, 1K only"),
    ("gemini-2.5-flash-image", "Nano Banana (2025, legacy)"),
]
ASPECT_RATIOS = ["1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"]
IMAGE_SIZES = ["1K", "2K", "4K"]
MODES = ("repaint", "room", "generate")
ENDPOINT = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
MAX_IMAGE_BYTES = 6_000_000
MAX_TOTAL_BYTES = 3_200_000      # all images together; Vercel caps a request body at 4.5 MB (base64 adds 1/3)
MAX_REPLY_B64 = 3_800_000        # and a response at 4.5 MB: bigger results are re-encoded as JPEG
MAX_DIRECTION = 1000
MAX_PROMPT = 8000
MAX_REFERENCES = 4
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")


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


def default_model() -> str:
    return os.environ.get("GEMINI_IMAGE_MODEL", DEFAULT_MODEL)


def options() -> dict:
    """What the browser's settings panel offers."""
    return {"models": [{"id": m, "label": t} for m, t in MODELS], "default_model": default_model(),
            "aspect_ratios": ASPECT_RATIOS, "image_sizes": IMAGE_SIZES, "modes": list(MODES),
            "max_references": MAX_REFERENCES}


# ---------------------------------------------------------------------------------------------- prompt
ROLE_TEXT = {
    "room": "a photo of the customer's room",
    "style": "a style reference: copy its lighting, mood, colour grading and camera look, not its contents",
    "material": "a material reference: make the ramp's wood and fabric look like this (colour, grain, sheen, "
                "texture) without changing its shape",
    "other": "an extra reference; use it as the direction says, otherwise as loose inspiration",
}


def _ramp_description(p: RampParams) -> str:
    wood = p.species if "plywood" in p.species.lower() else f"solid {p.species} boards"
    tread = ("grey anti-slip ribbed needle-punch carpet on the slopes and landings" if p.tread == "carpet"
             else "bare sanded wood walking surfaces")
    return (f"THE PRODUCT: a modular wooden dog ramp that lets a small dog walk up onto a bed. It is made of "
            f"{wood}, finished with {p.finish.lower()}, with {tread}. It is built from separate blocks standing "
            f"on small rubber feet: a front wedge from the floor, a box, and a top wedge reaching the mattress, "
            f"with hand-hold slots and side openings, exactly as in the 3D view. Real-world size: the top landing "
            f"is {p.height:.0f} mm above the floor and the ramp is {p.width:.0f} mm wide, so scale it correctly "
            f"against the bed, floorboards and furniture. It must look like a real, well-made piece of furniture "
            f"with visible wood grain, crisp edges and real contact shadows, not like a 3D render.")


def image_order(mode: str, include_view: bool, roles: list[str]) -> list[str]:
    """Which picture is image 1, 2, ... in the request ('view', or a reference role)."""
    refs = list(roles)
    if mode == "room" and "room" in refs:      # the room photo is the base image to edit
        refs.remove("room")
        order = ["room"] + (["view"] if include_view else []) + refs
    else:
        order = (["view"] if include_view else []) + refs
    return order


def _describe_images(order: list[str], mode: str) -> list[str]:
    lines = []
    first_room = True
    for i, what in enumerate(order, start=1):
        if what == "view":
            text = ("a 3D CAD preview of the ramp. Copy the ramp's design from it exactly (number and arrangement "
                    "of blocks, slopes, landings, slots, openings, proportions)")
            if mode == "repaint":
                text += ", and keep its camera angle and framing"
            else:
                text += ". It is only a design reference: do not copy its plain background, flat lighting or "
                text += "CAD look"
        elif what == "room" and first_room and mode == "room":
            text = "the customer's room photo. This is the photo to edit"
            first_room = False
        elif what == "room" and mode == "generate":
            text = ("a photo of the customer's room: build the new scene to look like this room (floor, walls, "
                    "furniture, colours, light). It does not have to be the identical view")
        else:
            text = ROLE_TEXT.get(what, ROLE_TEXT["other"])
        lines.append(f"- Image {i}: {text}.")
    return lines


def build_prompt(p: RampParams, style: str = "", roles: list[str] | None = None, mode: str = "repaint",
                 include_view: bool = True) -> str:
    """The whole instruction text, which the user can see and edit. The user's direction comes first and wins
    over every default; only the ramp's design (and, in repaint mode, the camera) is fixed."""
    roles = roles or []
    mode = mode if mode in MODES else "repaint"
    if mode == "room" and "room" not in roles:
        mode = "generate"                       # nothing to place the ramp into
    direction = (style or "").strip()[:MAX_DIRECTION]
    order = image_order(mode, include_view, roles)
    has_room = "room" in roles

    if mode == "repaint":
        task = ("TASK: Turn image 1, a 3D CAD preview, into a real photograph taken with a professional camera. "
                "Keep its camera angle, framing and the ramp's exact geometry; replace everything that looks "
                "computer-generated with real materials, real light and a real room.")
    elif mode == "room":
        task = ("TASK: Edit image 1, a real photo of the customer's room, so that it shows the dog ramp standing "
                "in it, as if it had really been there when the photo was taken. Keep the rest of the photo as it "
                "is: same camera, room, furniture and light. Put the ramp on the floor against the side of the "
                "bed, its top landing level with the mattress (if there is no bed, against the most sensible "
                "piece of furniture). Match the photo's perspective, lens, scale, white balance, grain and "
                "shadows so it blends in perfectly.")
    else:
        task = ("TASK: Create a brand-new, fully photorealistic photograph of the dog ramp in a real home, "
                "standing on the floor against the side of a bed with its top landing level with the mattress. "
                "Choose a natural camera position (for example a slightly elevated three-quarter view at about "
                "1.2 m) and compose it like an interior or product photo for a furniture catalogue.")

    lines = [task]
    if direction:
        lines += ["", "USER DIRECTION (highest priority: follow it exactly and visibly; it overrides every default "
                      "below, including room, floor, walls, light, time of day, bed, props, people and animals):",
                  direction]
    if order:
        lines += ["", "THE IMAGES:"] + _describe_images(order, mode)
    lines += ["", _ramp_description(p)]
    lines += ["", "PHOTOREALISM: it must be indistinguishable from a real photo: physically correct light and "
                  "shadows, true-to-life textures (wood grain, fabric weave, carpet fibres), natural imperfections, "
                  "realistic depth of field and lens behaviour. No CGI or illustration look, no plastic surfaces, "
                  "no text, labels, watermarks or grid lines."]
    defaults = []
    if mode != "room":
        if p.show_bed:
            defaults.append(f"A real, softly made bed with a frame and headboard in about colour {p.bed_frame_color} "
                            f"and bedding in about colour {p.bed_linen_color}.")
        if not has_room:
            defaults.append("A bright, tidy, lived-in bedroom with a wooden floor, a rug and a few personal items.")
        defaults.append("Soft natural daylight from a window, gentle shadows.")
    defaults.append("No people and no animals.")
    lines += ["", "DEFAULTS (use only where the user direction and the images say nothing else):"]
    lines += [f"- {d}" for d in defaults]
    if direction:
        lines += ["", f"Remember, the user's direction comes first: {direction}"]
    return "\n".join(lines)


# ---------------------------------------------------------------------------------------------- request
def _decode(image_b64: str, what: str) -> tuple[str, str, int]:
    """(mime, base64 data, decoded size) for a data: URL or bare base64 PNG."""
    mime, data = "image/png", image_b64
    if image_b64.startswith("data:"):
        head, _, data = image_b64.partition(",")
        mime = head[5:].split(";")[0] or "image/png"
    if mime not in IMAGE_TYPES:
        raise RenderError(400, f"The {what} must be a PNG, JPEG or WebP image.")
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise RenderError(400, f"The {what} could not be read.")
    if not raw:
        raise RenderError(400, f"The {what} is empty.")
    if len(raw) > MAX_IMAGE_BYTES:
        raise RenderError(413, f"The {what} is too large.")
    return mime, data, len(raw)


def _clean_model(model: str | None) -> str:
    model = (model or "").strip() or default_model()
    if model.startswith("models/"):
        model = model[7:]
    if not re.fullmatch(r"[a-z0-9][a-z0-9.\-]{2,80}", model):
        raise RenderError(400, f"'{model}' is not a valid model name.")
    return model


def build_body(p: RampParams, image_b64: str = "", style: str = "", references: list[dict] | None = None,
               mode: str = "repaint", prompt: str | None = None, include_view: bool = True,
               aspect_ratio: str | None = None, image_size: str | None = None, temperature: float | None = None,
               seed: int | None = None, thinking: str | None = None) -> dict:
    references = list(references or [])
    if len(references) > MAX_REFERENCES:
        raise RenderError(400, f"Use at most {MAX_REFERENCES} reference images.")
    include_view = include_view and bool(image_b64)
    if not include_view and not references:
        raise RenderError(400, "Send the 3D view or at least one reference image.")
    refs, roles, total = [], [], 0
    for i, ref in enumerate(references):
        role = ref.get("role") if ref.get("role") in ROLE_TEXT else "other"
        mime, data, size = _decode(str(ref.get("image", "")), f"reference image {i + 1}")
        refs.append((role, mime, data))
        roles.append(role)
        total += size
    view = None
    if include_view:
        mime, data, size = _decode(image_b64, "3D view")
        view = (mime, data)
        total += size
    if total > MAX_TOTAL_BYTES:
        raise RenderError(413, "The images are too large together; use fewer or smaller reference images.")

    mode = mode if mode in MODES else "repaint"
    if mode == "room" and "room" not in roles:
        mode = "generate"
    parts = []
    pending = list(refs)
    for what in image_order(mode, include_view, roles):
        if what == "view":
            parts.append({"inline_data": {"mime_type": view[0], "data": view[1]}})
        else:
            k = next(j for j, r in enumerate(pending) if r[0] == what)
            _, rmime, rdata = pending.pop(k)
            parts.append({"inline_data": {"mime_type": rmime, "data": rdata}})
    text = (prompt or "").strip()[:MAX_PROMPT] or build_prompt(p, style, roles, mode, include_view)
    parts.append({"text": text})

    config: dict = {"responseModalities": ["TEXT", "IMAGE"]}
    image_config = {}
    if aspect_ratio:
        if aspect_ratio not in ASPECT_RATIOS:
            raise RenderError(400, f"Aspect ratio must be one of {', '.join(ASPECT_RATIOS)}.")
        image_config["aspectRatio"] = aspect_ratio
    if image_size:
        if image_size not in IMAGE_SIZES:
            raise RenderError(400, f"Image size must be one of {', '.join(IMAGE_SIZES)}.")
        image_config["imageSize"] = image_size
    if image_config:
        config["imageConfig"] = image_config
    if temperature is not None:
        config["temperature"] = max(0.0, min(2.0, float(temperature)))
    if seed is not None:
        config["seed"] = int(seed)
    if thinking in ("minimal", "high"):
        config["thinkingConfig"] = {"thinkingLevel": thinking}
    return {"contents": [{"role": "user", "parts": parts}], "generationConfig": config}


def _post(model: str, body: dict, key: str, timeout: float) -> dict:
    req = urllib.request.Request(ENDPOINT.format(model=model), data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "x-goog-api-key": key})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def render(p: RampParams, image_b64: str = "", style: str = "", references: list[dict] | None = None,
           model: str | None = None, timeout: float = 270, **settings) -> dict:
    key = api_key()
    if not key:
        raise RenderError(503, "AI rendering is not set up yet: add a GEMINI_API_KEY environment variable in "
                               "Vercel (Project → Settings → Environment Variables) and redeploy.")
    model = _clean_model(model)
    body = build_body(p, image_b64, style, references, **settings)
    try:
        try:
            out = _post(model, body, key, timeout)
        except urllib.error.HTTPError as e:
            # Newer API versions moved imageConfig to responseFormat.image; retry once in that shape.
            detail = e.read().decode("utf-8", "replace")
            ic = body["generationConfig"].get("imageConfig")
            if e.code == 400 and ic and "imageConfig" in detail:
                cfg = dict(body["generationConfig"])
                cfg.pop("imageConfig")
                cfg["responseFormat"] = {"image": ic}
                out = _post(model, {**body, "generationConfig": cfg}, key, timeout)
            else:
                raise urllib.error.HTTPError(e.url, e.code, e.msg, e.hdrs, io.BytesIO(detail.encode()))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read()).get("error", {}).get("message", "")
        except Exception:  # noqa: BLE001
            msg = ""
        raise RenderError(502, f"Gemini returned an error ({e.code}){': ' + msg if msg else ''}")
    except (urllib.error.URLError, TimeoutError) as e:
        raise RenderError(504, f"Could not reach Gemini: {getattr(e, 'reason', e)}")
    res = parse_response(out)
    res["model"] = model
    return res


def _shrink(mime: str, data: str) -> tuple[str, str]:
    """Large results (2K/4K PNG) won't fit through Vercel's 4.5 MB response limit: re-encode them as JPEG."""
    if len(data) <= MAX_REPLY_B64:
        return mime, data
    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
    for q in (92, 85, 75):
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=q, optimize=True)
        out = base64.b64encode(buf.getvalue()).decode()
        if len(out) <= MAX_REPLY_B64:
            break
    return "image/jpeg", out


def parse_response(out: dict) -> dict:
    text = []
    for cand in out.get("candidates", []):
        for part in (cand.get("content") or {}).get("parts", []):
            if part.get("thought"):
                continue
            blob = part.get("inlineData") or part.get("inline_data")
            if blob and blob.get("data"):
                mime = blob.get("mimeType") or blob.get("mime_type") or "image/png"
                mime, data = _shrink(mime, blob["data"])
                return {"image": f"data:{mime};base64,{data}", "note": " ".join(text).strip()}
            if part.get("text"):
                text.append(part["text"])
        if cand.get("finishReason") not in (None, "STOP") and not text:
            text.append(f"finish reason {cand['finishReason']}")
    reason = (out.get("promptFeedback") or {}).get("blockReason") or " ".join(text).strip()
    raise RenderError(502, "Gemini did not return an image" + (f" ({reason})." if reason else "."))
