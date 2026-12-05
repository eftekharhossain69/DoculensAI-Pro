"""DocuLens backend (FastAPI). Run: uvicorn main:app --host 0.0.0.0 --port 8000

Routes come from the Colab notebook (cells 12-14). The shared access-code gate is kept for now and is
replaced by Supabase authentication in Phase 5/6.
"""
import hmac, json, shutil, tempfile
from pathlib import Path

from fastapi import Body, Depends, FastAPI, File, Form, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

import ocr_engine as oe
from ocr_engine import (APP_NAME, APP_VERSION, CONFIG, ENGINE_CHOICES, EXPORT_FORMATS, LANGUAGES, MODE_CHOICES,
                        THRESHOLD_CHOICES, OCRError, build_enhance_opts, make_record, log, ocr_single_file,
                        precheck_engine)
from pdf_processor import export_records, process_pdf_file
import ai_regeneration as ai
from ai_regeneration import AIError, _secret

ACCESS_CODE = _secret("DOCULENS_ACCESS_CODE")
FRONTEND_ORIGINS = [o.strip() for o in (_secret("FRONTEND_ORIGINS") or "http://localhost:3000").split(",") if o.strip()]

app = FastAPI(title=APP_NAME, version=APP_VERSION)
app.add_middleware(CORSMiddleware, allow_origins=FRONTEND_ORIGINS, allow_methods=["GET", "POST", "DELETE"],
                   allow_headers=["Content-Type", "X-Access-Code"], allow_credentials=False)


class AccessDenied(Exception):
    pass


def _gate(request: Request):
    """When an access code is set, every API route except health/status requires it."""
    if ACCESS_CODE and not hmac.compare_digest(request.headers.get("x-access-code", "").encode("utf-8"),
                                               ACCESS_CODE.encode("utf-8")):
        raise AccessDenied()


def _err(message, code=400):
    return JSONResponse({"error": message}, status_code=code)


@app.exception_handler(AccessDenied)
async def _denied(request, exc):
    return JSONResponse({"error": "Access code required.", "locked": True}, status_code=401)


@app.exception_handler(Exception)
async def _unexpected(request, exc):
    log.warning("Unhandled web error: %s", type(exc).__name__)      # type only: never the content
    return _err("Unexpected server error. Please try again.", 500)


def _clean_settings(raw):
    """Accept only known values from the browser; anything else falls back to a safe default."""
    try:
        s = json.loads(raw or "{}")
        if not isinstance(s, dict):
            s = {}
    except ValueError:
        s = {}
    o = s.get("opts") if isinstance(s.get("opts"), dict) else {}
    try:
        contrast = min(2.5, max(0.5, float(o.get("contrast", 1.0))))
    except (TypeError, ValueError):
        contrast = 1.0
    threshold = o.get("threshold") if o.get("threshold") in THRESHOLD_CHOICES else "None"
    return {
        "engine": s.get("engine") if s.get("engine") in ENGINE_CHOICES else ENGINE_CHOICES[0],
        "lang": s.get("lang") if s.get("lang") in LANGUAGES else "English",
        "mode": s.get("mode") if s.get("mode") in MODE_CHOICES else MODE_CHOICES[0],
        "force_ocr": bool(s.get("force_ocr")),
        "opts": build_enhance_opts(o.get("grayscale"), o.get("denoise"), o.get("sharpen"), contrast,
                                   o.get("resize", True), o.get("auto_rotate", True), threshold,
                                   o.get("use_original")),
    }


def _save_upload(file: UploadFile, tmp: Path):
    """Stream the upload to a temp file, refusing anything over the size limit. Returns the path or None."""
    ext = Path(file.filename or "").suffix.lower()[:8]
    path = tmp / f"upload{ext}"
    limit, written = CONFIG["MAX_FILE_MB"] * 1024 * 1024, 0
    with open(path, "wb") as out:
        while True:
            chunk = file.file.read(1024 * 1024)
            if not chunk:
                break
            written += len(chunk)
            if written > limit:
                return None
            out.write(chunk)
    return path


@app.get("/health")
def health():
    return {"status": "ok", "version": APP_VERSION}


@app.get("/api/status")
def status():
    languages = [{"name": n, "tesseract": c["tess"] in oe.installed_tesseract_langs()} for n, c in LANGUAGES.items()]
    return {"version": APP_VERSION, "gpu": oe.GPU_AVAILABLE, "easyocr": oe.EASYOCR_IMPORTED, "languages": languages,
            "engines": [{"name": n} for n in ENGINE_CHOICES],
            "limits": {"max_file_mb": CONFIG["MAX_FILE_MB"], "max_pdf_pages": CONFIG["MAX_PDF_PAGES"],
                       "max_batch_files": CONFIG["MAX_BATCH_FILES"]},
            "ai": {"enabled": bool(ai.gemini_key()), "focus": [{"id": k, "label": v} for k, v in ai.AI_FOCUS.items()],
                   "languages": ai.AI_LANGS},
            "locked": bool(ACCESS_CODE)}


@app.post("/api/ocr", dependencies=[Depends(_gate)])
def ocr(file: UploadFile = File(...), kind: str = Form("image"), display_name: str = Form(""),
        settings: str = Form("{}")):
    """Process ONE uploaded file (image or PDF). The upload never stays on disk."""
    kind = "pdf" if kind == "pdf" else "image"
    cfg = _clean_settings(settings)
    name = Path(display_name or file.filename or "file").name[:200] or "file"
    problem = precheck_engine(cfg["engine"], cfg["lang"])
    if problem:
        return _err(problem)
    tmp = Path(tempfile.mkdtemp(dir=oe.APP_TEMP_ROOT, prefix="up_"))
    try:
        path = _save_upload(file, tmp)
        if path is None:
            return _err(f"The file is larger than {CONFIG['MAX_FILE_MB']} MB.", 413)
        if kind == "pdf":
            records = process_pdf_file(str(path), cfg["engine"], cfg["lang"], cfg["mode"], cfg["opts"],
                                       cfg["force_ocr"], None, name)
        else:
            records = [ocr_single_file(str(path), cfg["engine"], cfg["lang"], cfg["mode"], cfg["opts"], name)]
        return {"records": records}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@app.post("/api/export", dependencies=[Depends(_gate)])
def export(payload: dict = Body(...)):
    """Build TXT / DOCX / PDF / XLSX from the (possibly edited) results sent by the browser."""
    fmt = str(payload.get("format", "")).upper()
    raw = payload.get("records")
    if fmt not in EXPORT_FORMATS or not isinstance(raw, list) or not raw:
        return _err("Nothing to export, or the format is unknown.")
    records = []
    for r in raw[:2000]:
        if not isinstance(r, dict):
            continue
        page = r.get("page")
        records.append(make_record(
            str(r.get("file", "file"))[:200], page if isinstance(page, int) else None,
            "pdf" if r.get("kind") == "pdf" else "image", str(r.get("text", ""))[:2_000_000],
            str(r.get("status", "Success"))[:30], None, str(r.get("engine", ""))[:60],
            str(r.get("method", ""))[:60], str(r.get("message", ""))[:500]))
    try:
        path = export_records(records, fmt, title=f"{APP_NAME} export", stem=records[0]["file"])
    except OCRError as exc:
        return _err(str(exc))
    return FileResponse(path, filename=Path(path).name)


@app.post("/api/ai/analyze", dependencies=[Depends(_gate)])
def ai_analyze(request: Request, file: UploadFile = File(...), focus: str = Form("general"),
               language: str = Form("English")):
    """Analyse ONE image with Gemini. The image never stays on disk."""
    if not ai.gemini_key():
        return _err("AI is not set up yet. Set the GOOGLE_API_KEY environment variable.", 503)
    focus = focus if focus in ai.AI_FOCUS else "general"
    language = language if language in ai.AI_LANGS else "English"
    tmp = Path(tempfile.mkdtemp(dir=oe.APP_TEMP_ROOT, prefix="ai_"))
    try:
        path = _save_upload(file, tmp)
        if path is None:
            return _err(f"The file is larger than {CONFIG['MAX_FILE_MB']} MB.", 413)
        data = ai.prepare_ai_image(str(path))
        usage = ai._ai_rate_check(ai._client_id(request))
        return {"result": ai.analyze_image_with_gemini(data, focus, language), "usage": usage}
    except AIError as exc:
        return _err(str(exc), 429 if "limit reached" in str(exc) else 502)
    except OCRError as exc:
        return _err(str(exc), 400)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
