"""DocuLens Gemini integration (image analysis with a structured JSON schema).

Extracted from the Colab notebook (cell 13). Per-field AI *regeneration* (the "Regenerate with AI"
flow with accept/reject) does not exist in the notebook yet; it is built on top of this module in Phase 7.
"""
import os, io, re, time, collections, threading
from typing import List

from pydantic import BaseModel

from ocr_engine import OCRError, load_image_safely, validate_upload


def _secret(name):
    """Read a Colab secret (when running in Colab) or an environment variable. None when not set."""
    try:
        from google.colab import userdata
        value = userdata.get(name)
        if value:
            return value
    except Exception:
        pass
    return os.environ.get(name) or None


# SECRETS (Colab: click the 🔑 icon on the left, add each secret, switch "Notebook access" ON):
#   GOOGLE_API_KEY          required for AI Image Recognition (get one at aistudio.google.com)
#   DOCULENS_ACCESS_CODE    optional; REQUIRED before you share the site with anyone (see Cell 15)
#   GEMINI_MODEL            optional; force a specific model name (otherwise the best Flash model is picked)
# ⚠️ PRIVACY: AI Image Recognition SENDS THE IMAGE TO GOOGLE. Do not use it for confidential images.





# ---------------------------------------------------------------------
# 2) AI Image Recognition (Gemini)
# ---------------------------------------------------------------------
AI_CONFIG = {
    "MODEL": _secret("GEMINI_MODEL"),                       # None = pick automatically
    "MODEL_PREFERENCE": ["gemini-2.5-flash", "gemini-3.5-flash", "gemini-3.6-flash", "gemini-3-flash-preview"],
    "MAX_IMAGE_SIDE": 2048,       # images are shrunk to this before sending (cheaper and faster)
    "PER_HOUR": 20,               # analyses allowed per visitor per hour (protects your Gemini quota)
    "PER_DAY": 100,               # analyses allowed per visitor per day
}
AI_FOCUS = {
    "general": "General description",
    "product": "Product and apparel details",
    "text": "Read the text in the image",
}
AI_LANGS = ["English", "Bengali", "Hindi", "Arabic", "French", "Spanish"]
AI_FOCUS_TEXT = {
    "general": "Give a clear general analysis: what the image shows, the main objects, the setting, colours and any readable text.",
    "product": ("Treat the image as a product photo. Identify the product type and list detailed attributes in the attributes field "
                "(for example: item type, colour(s), pattern, fabric or material look, fit or style, neckline, sleeves, closure, "
                "visible brand marks, condition). For clothing be especially specific."),
    "text": "Focus on reading: transcribe ALL visible text exactly in visible_text, keeping line breaks. Keep the description short.",
}


class AIError(OCRError):
    """A problem with the AI request that we can explain in plain language."""


class AIAttribute(BaseModel):
    name: str
    value: str


class AIAnalysis(BaseModel):
    """The structure Gemini must return."""
    summary: str
    detailed_description: str
    category: str
    scene: str
    objects: List[str]
    visible_text: str
    text_language: str
    dominant_colors: List[str]
    tags: List[str]
    attributes: List[AIAttribute]
    uncertainty_notes: str


def gemini_key():
    return _secret("GOOGLE_API_KEY")


_GEMINI = {"key": None, "client": None, "model": None, "available": []}


def _gemini_client(key):
    if _GEMINI["client"] is None or _GEMINI["key"] != key:
        from google import genai
        _GEMINI.update(key=key, client=genai.Client(api_key=key), model=None, available=[])
    return _GEMINI["client"]


_SKIP_WORDS = ("image", "tts", "live", "audio", "embed", "robot", "omni", "translate", "transcribe",
               "imagen", "veo", "aqa", "learnlm", "gemma", "computer-use")


def _available_models(client):
    """Ask Google which Gemini models THIS key can use for generateContent (names only, no secrets)."""
    names = []
    try:
        for m in client.models.list():
            actions = getattr(m, "supported_actions", None)
            name = str(m.name).split("/")[-1]
            if (not actions or "generateContent" in actions) and name.startswith("gemini") \
                    and not any(w in name for w in _SKIP_WORDS):
                names.append(name)
    except Exception:
        pass
    return sorted(set(names))


def _candidate_models(client):
    """Models to try, best first: your GEMINI_MODEL, then preferred models your key can see, then any Flash/Pro model."""
    if _GEMINI["model"]:
        return [_GEMINI["model"]]
    avail = _available_models(client)
    _GEMINI["available"] = avail
    flash = sorted((n for n in avail if "flash" in n and "lite" not in n), reverse=True)
    lite = sorted((n for n in avail if "flash" in n and "lite" in n), reverse=True)
    pro = sorted((n for n in avail if "pro" in n), reverse=True)
    ordered = ([AI_CONFIG["MODEL"]] if AI_CONFIG["MODEL"] else []) + [p for p in AI_CONFIG["MODEL_PREFERENCE"] if p in avail] + flash + lite + pro
    if not avail:                                  # could not list models: fall back to the preference list
        ordered += AI_CONFIG["MODEL_PREFERENCE"]
    seen, out = set(), []
    for m in ordered:
        if m and m not in seen:
            seen.add(m)
            out.append(m)
    return out[:6]


def _ai_prompt(focus, language):
    return ("You are an expert image analyst. Look carefully at the image and fill every field of the JSON schema. "
            "Be specific and factual. If you are unsure about something, say so in uncertainty_notes instead of guessing. "
            "Transcribe any text visible in the image exactly as written in visible_text (empty string if there is none). "
            "Never identify real people by name and never guess sensitive personal traits; describe only what is visible. "
            + AI_FOCUS_TEXT[focus] + f" Write every field except visible_text in {language}.")


def _scrub(text):
    """Shorten an error text and make sure an API key can never appear in it."""
    t = str(text)
    key = gemini_key()
    if key:
        t = t.replace(key, "***")
    return re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "***", t)[:220]


def _ai_error_kind(exc):
    """'model' = this model name is not available to your key, 'schema' = the model rejects structured output, else 'other'."""
    msg = f"{type(exc).__name__} {exc}".lower()
    if (("404" in msg or "not_found" in msg or "not found" in msg) and "model" in msg) \
            or "is not supported for generatecontent" in msg or "no longer available" in msg:
        return "model"
    if ("invalid_argument" in msg or "400" in msg) and any(w in msg for w in
                                                          ("schema", "response_mime", "json mode", "responseschema")):
        return "schema"
    return "other"


def _ai_error_from(exc):
    """Turn a Gemini/network exception into a safe, helpful message (the API key is always scrubbed)."""
    msg = f"{type(exc).__name__} {exc}".lower()
    if "429" in msg or "resource_exhausted" in msg or "quota" in msg:
        return AIError("The Gemini quota is used up for now. Please wait a minute and try again.")
    if "api key" in msg or "api_key" in msg or "permission_denied" in msg or "401" in msg or "403" in msg:
        return AIError("Gemini rejected the API key. Check GOOGLE_API_KEY in the Colab Secrets and that the key is enabled.")
    if "safety" in msg or "blocked" in msg:
        return AIError("Gemini declined to analyse this image (safety filter).")
    return AIError(f"The Gemini request failed ({type(exc).__name__}): {_scrub(exc)}")


def _parse_json(raw):
    """Parse Gemini's JSON, tolerating a ```json fence or extra words around it."""
    import json as _j
    try:
        return _j.loads(raw)
    except ValueError:
        a, b = raw.find("{"), raw.rfind("}")
        if a != -1 and b > a:
            try:
                return _j.loads(raw[a:b + 1])
            except ValueError:
                pass
    raise AIError("Gemini returned an answer in an unexpected format. Please try again.")


def _short(value, limit):
    return str(value or "").strip()[:limit]


def _short_list(values, limit_items=30, limit_chars=120):
    return [_short(v, limit_chars) for v in (values or [])[:limit_items] if str(v or "").strip()]


def _ai_report(r):
    """A readable text version of the result (used for copy, TXT, DOCX, PDF and XLSX downloads)."""
    lines = [f"Summary: {r['summary']}", f"Category: {r['category']}"]
    if r["scene"]:
        lines.append(f"Scene: {r['scene']}")
    lines += ["", "Description:", r["description"], ""]
    if r["objects"]:
        lines.append("Objects: " + ", ".join(r["objects"]))
    lines += ["", "Text found in the image:", r["visible_text"] or "(none detected)", ""]
    if r["colors"]:
        lines.append("Colours: " + ", ".join(r["colors"]))
    if r["attributes"]:
        lines.append("Details:")
        lines += [f"  - {a['name']}: {a['value']}" for a in r["attributes"]]
    if r["tags"]:
        lines.append("Tags: " + ", ".join(r["tags"]))
    if r["notes"]:
        lines += ["", "Notes: " + r["notes"]]
    return "\n".join(lines).strip()


def _clean_ai(data, model):
    """Validate and trim what Gemini returned so the browser only ever receives safe, bounded data."""
    if not isinstance(data, dict):
        raise AIError("Gemini returned an answer in an unexpected format. Please try again.")
    attrs = []
    for a in (data.get("attributes") or [])[:40]:
        if isinstance(a, dict) and str(a.get("name", "")).strip():
            attrs.append({"name": _short(a.get("name"), 60), "value": _short(a.get("value"), 200)})
    result = {
        "summary": _short(data.get("summary"), 400), "description": _short(data.get("detailed_description"), 4000),
        "category": _short(data.get("category"), 80), "scene": _short(data.get("scene"), 300),
        "objects": _short_list(data.get("objects")), "visible_text": _short(data.get("visible_text"), 20000),
        "text_language": _short(data.get("text_language"), 40), "colors": _short_list(data.get("dominant_colors"), 12, 40),
        "tags": _short_list(data.get("tags"), 25, 40), "attributes": attrs,
        "notes": _short(data.get("uncertainty_notes"), 500), "model": model,
    }
    if not (result["summary"] or result["description"]):
        raise AIError("Gemini returned an empty answer. Please try again.")
    result["report"] = _ai_report(result)
    return result


def prepare_ai_image(path):
    """Validate the upload, shrink it, and return JPEG bytes ready to send to Gemini."""
    validate_upload(path, "image")
    img, _ = load_image_safely(path)
    img.thumbnail((AI_CONFIG["MAX_IMAGE_SIDE"], AI_CONFIG["MAX_IMAGE_SIDE"]))
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=90)
    return buf.getvalue()


def analyze_image_with_gemini(image_bytes, focus="general", language="English"):
    """Send ONE image to Gemini. Tries the best model your key can use; if a model is unavailable it tries the next."""
    key = gemini_key()
    if not key:
        raise AIError("AI is not set up. Add GOOGLE_API_KEY under the 🔑 Secrets icon in Colab, switch 'Notebook access' on, "
                      "then restart the launch cell.")
    try:
        from google.genai import types
        client = _gemini_client(key)
        models = _candidate_models(client)
    except Exception as exc:
        raise _ai_error_from(exc)
    prompt, tried = _ai_prompt(focus, language), []
    for model in models:
        for use_schema in (True, False):           # some models reject structured output: retry once without it
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=[types.Part.from_bytes(data=image_bytes, mime_type="image/jpeg"), prompt],
                    config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.2,
                                                       response_schema=AIAnalysis if use_schema else None))
                raw = response.text
            except Exception as exc:
                kind = _ai_error_kind(exc)
                if kind == "model":
                    tried.append(model)
                    break                           # try the next model
                if kind == "schema" and use_schema:
                    continue
                raise _ai_error_from(exc)
            if not raw:
                raise AIError("Gemini returned no answer (the image may have been blocked by its safety filters).")
            _GEMINI["model"] = model                # remember the model that worked
            return _clean_ai(_parse_json(raw), model)
    seen = ", ".join(_GEMINI.get("available") or []) or "none (the model list could not be read)"
    raise AIError(f"No Gemini model worked with your key (tried: {', '.join(tried) or 'none'}). "
                  f"Models your key can see: {seen}. Set a GEMINI_MODEL secret with one of them and restart the launch cell.")


# ---- simple per-visitor rate limit (protects your Gemini quota) ----
_AI_HITS = collections.defaultdict(list)
_AI_LOCK = threading.Lock()


def _client_id(request):
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")


def _ai_rate_check(client_id):
    now = time.time()
    with _AI_LOCK:
        hits = [t for t in _AI_HITS[client_id] if now - t < 86400]
        if len([t for t in hits if now - t < 3600]) >= AI_CONFIG["PER_HOUR"]:
            raise AIError(f"Hourly AI limit reached ({AI_CONFIG['PER_HOUR']} analyses). Please try again later.")
        if len(hits) >= AI_CONFIG["PER_DAY"]:
            raise AIError(f"Daily AI limit reached ({AI_CONFIG['PER_DAY']} analyses). Please try again tomorrow.")
        hits.append(now)
        _AI_HITS[client_id] = hits
        return {"hour_left": AI_CONFIG["PER_HOUR"] - len([t for t in hits if now - t < 3600]),
                "day_left": AI_CONFIG["PER_DAY"] - len(hits)}


