"""DocuLens OCR engine: configuration, image preprocessing, Tesseract/EasyOCR, upload validation.

Extracted from the Colab notebook (cells 3-7) with the logic unchanged.
"""
import os, re, gc, time, shutil, logging, tempfile, threading
from pathlib import Path
from statistics import median

import numpy as np
import cv2
import pytesseract
from pytesseract import Output
from PIL import Image, ImageOps

# EasyOCR is optional: if it is missing, DocuLens still works with Tesseract.
try:
    import easyocr
    EASYOCR_IMPORTED = True
except Exception:
    easyocr = None
    EASYOCR_IMPORTED = False

try:
    import torch
    GPU_AVAILABLE = bool(torch.cuda.is_available())
except Exception:
    GPU_AVAILABLE = False

APP_NAME = "DocuLens"
APP_VERSION = "1.0.0"

# Logging: warnings only. Extracted text is NEVER passed to the logger.
logging.basicConfig(level=logging.WARNING)
log = logging.getLogger("doculens")

# Refuse "decompression bomb" images (tiny files that expand to gigantic bitmaps).
Image.MAX_IMAGE_PIXELS = 80_000_000

CONFIG = {
    "MAX_FILE_MB": 25,              # largest single upload allowed
    "MAX_PDF_PAGES": 50,            # longest PDF allowed
    "MAX_BATCH_FILES": 30,          # most files per submission
    "MAX_IMAGE_SIDE": 3000,         # larger images are shrunk to this (pixels) before OCR
    "MIN_IMAGE_SIDE": 1000,         # smaller images are enlarged up to this before OCR
    "PDF_RENDER_DPI": 200,          # resolution used when a scanned PDF page is turned into an image
    "MAX_RENDER_SIDE": 3500,        # hard cap on a rendered PDF page (pixels)
    "PDF_TEXT_MIN_CHARS": 25,       # a PDF page with fewer text characters is treated as scanned
    "AUTO_CONFIDENCE_THRESHOLD": 70,  # Automatic mode tries the second engine below this confidence
    "EXPORT_MAX_AGE_MIN": 30,       # exported files are deleted after this many minutes
    "MAX_HISTORY_RUNS": 50,         # session history length
}

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif", ".gif"}
PDF_EXTENSIONS = {".pdf"}
ALLOWED_IMAGE_FORMATS = {"JPEG", "PNG", "WEBP", "BMP", "TIFF", "GIF"}   # checked against real file content

# Language name -> language code for each engine. Only languages whose data is really installed
# will work; the app checks this at run time and says so clearly when something is missing.
LANGUAGES = {
    "English": {"tess": "eng", "easy": "en"},
    "Bengali": {"tess": "ben", "easy": "bn"},
    "Hindi":   {"tess": "hin", "easy": "hi"},
    "Arabic":  {"tess": "ara", "easy": "ar"},
    "French":  {"tess": "fra", "easy": "fr"},
    "Spanish": {"tess": "spa", "easy": "es"},
}
RTL_LANGUAGES = {"Arabic"}

ENGINE_CHOICES = ["Automatic (best available)", "Tesseract", "EasyOCR"]
MODE_CHOICES = ["Simple OCR", "Formatted OCR"]
THRESHOLD_CHOICES = ["None", "Otsu (global)", "Adaptive (local)"]
EXPORT_FORMATS = ["TXT", "DOCX", "PDF", "XLSX"]

# Temporary storage. Uploaded files are NOT copied anywhere by DocuLens; only exports are written here,
# and they are deleted automatically (see cleanup_old_exports in Cell 10).
APP_TEMP_ROOT = Path(os.environ.get("DOCULENS_TEMP_DIR") or tempfile.gettempdir()) / "doculens"
EXPORT_DIR = APP_TEMP_ROOT / "exports"
shutil.rmtree(APP_TEMP_ROOT, ignore_errors=True)       # fresh start on every (re)run
EXPORT_DIR.mkdir(parents=True, exist_ok=True)


class OCRError(Exception):
    """A problem we can explain to the user in plain language (corrupt file, missing language, ...)."""


def load_image_safely(path):
    """Open an image, fix camera rotation (EXIF), flatten transparency onto white, return (RGB image, frame count).
    Only the first frame of GIF/TIFF files is used."""
    try:
        with Image.open(path) as im:
            frames = getattr(im, "n_frames", 1)
            im.seek(0)
            im = ImageOps.exif_transpose(im)
            has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            if has_alpha:
                rgba = im.convert("RGBA")
                out = Image.new("RGB", rgba.size, (255, 255, 255))
                out.paste(rgba, mask=rgba.split()[-1])
            else:
                out = im.convert("RGB")
            out.load()
            return out, frames
    except Image.DecompressionBombError:
        raise OCRError("The image is too large to process safely.")
    except OCRError:
        raise
    except Exception as exc:
        raise OCRError(f"The image could not be read ({type(exc).__name__}). The file may be damaged.")


def smart_resize(arr):
    """Shrink very large images (speed/memory) and enlarge very small ones (accuracy)."""
    h, w = arr.shape[:2]
    longest = max(h, w)
    if longest > CONFIG["MAX_IMAGE_SIDE"]:
        scale = CONFIG["MAX_IMAGE_SIDE"] / longest
        return cv2.resize(arr, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    if longest < CONFIG["MIN_IMAGE_SIDE"]:
        scale = min(2.0, CONFIG["MIN_IMAGE_SIDE"] / longest)
        if scale > 1.05:
            return cv2.resize(arr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)
    return arr


def auto_rotate(arr):
    """Detect 90/180/270-degree rotation with Tesseract's orientation detector (OSD).
    If the page has too little text to decide, the image is left untouched."""
    try:
        small = arr
        if max(arr.shape[:2]) > 1600:
            s = 1600 / max(arr.shape[:2])
            small = cv2.resize(arr, (int(arr.shape[1] * s), int(arr.shape[0] * s)), interpolation=cv2.INTER_AREA)
        osd = pytesseract.image_to_osd(Image.fromarray(small), config="--psm 0", output_type=Output.DICT, timeout=30)
        angle = int(osd.get("rotate", 0))
        confidence = float(osd.get("orientation_conf", 0))
        if angle in (90, 180, 270) and confidence >= 2.0:
            code = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}[angle]
            return cv2.rotate(arr, code)
    except Exception:
        pass   # OSD needs enough text; failing quietly is the correct behaviour here
    return arr


def enhance_image(img, opts):
    """Apply the optional enhancement steps chosen by the user and return a PIL image.
    opts keys: use_original, resize, auto_rotate, grayscale, denoise, contrast, sharpen, threshold."""
    if opts.get("use_original"):
        return img
    arr = np.array(img)                                   # RGB uint8
    if opts.get("resize", True):
        arr = smart_resize(arr)
    if opts.get("auto_rotate"):
        arr = auto_rotate(arr)
    threshold = str(opts.get("threshold", "None"))
    if opts.get("grayscale") or threshold != "None":      # thresholding needs a grey image
        arr = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)
    if opts.get("denoise"):
        if arr.ndim == 2:
            arr = cv2.fastNlMeansDenoising(arr, None, 10, 7, 15)
        else:
            arr = cv2.fastNlMeansDenoisingColored(arr, None, 7, 7, 7, 15)
    contrast = float(opts.get("contrast", 1.0))
    if abs(contrast - 1.0) > 0.01:
        arr = np.clip((arr.astype(np.float32) - 128.0) * contrast + 128.0, 0, 255).astype(np.uint8)
    if opts.get("sharpen"):
        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype=np.float32)
        arr = cv2.filter2D(arr, -1, kernel)
    if threshold.startswith("Otsu"):
        arr = cv2.threshold(arr, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    elif threshold.startswith("Adaptive"):
        arr = cv2.adaptiveThreshold(arr, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY, 31, 15)
    return Image.fromarray(arr)


def build_enhance_opts(grayscale, denoise, sharpen, contrast, resize, rotate, threshold, original):
    """Turn the Settings-tab controls into one options dictionary."""
    return {"use_original": bool(original), "grayscale": bool(grayscale), "denoise": bool(denoise),
            "sharpen": bool(sharpen), "contrast": float(contrast), "resize": bool(resize),
            "auto_rotate": bool(rotate), "threshold": threshold or "None"}


DEFAULT_ENHANCE = build_enhance_opts(False, False, False, 1.0, True, True, "None", False)


OCR_LOCK = threading.RLock()      # OCR engines are not thread-safe: run one recognition at a time
_EASY_READERS = {}                # model cache: models are loaded once per session
_TESS_LANGS = None

# Optional "external" engines (for example Gemini in Cell 14) register themselves here:
#   name -> {"precheck": fn(lang) -> message or None, "run": fn(img, lang, mode) -> result dict}
# They are never used by "Automatic" mode, because they send images to an outside service.
EXTERNAL_ENGINES = {}


def installed_tesseract_langs():
    """Language data files that are really installed for Tesseract (cached)."""
    global _TESS_LANGS
    if _TESS_LANGS is None:
        try:
            _TESS_LANGS = set(pytesseract.get_languages(config=""))
        except Exception:
            _TESS_LANGS = set()
    return _TESS_LANGS


def tesseract_ready(lang_name):
    return LANGUAGES[lang_name]["tess"] in installed_tesseract_langs()


def get_easyocr_reader(lang_name):
    """Load (once) and return an EasyOCR reader. Uses the GPU if available, otherwise the CPU."""
    if not EASYOCR_IMPORTED:
        raise OCRError("EasyOCR is not installed. Re-run Cell 2, or choose the Tesseract engine.")
    codes = [LANGUAGES[lang_name]["easy"]]
    if codes[0] != "en":
        codes.append("en")
    key = tuple(codes)
    with OCR_LOCK:
        if key not in _EASY_READERS:
            try:
                _EASY_READERS[key] = easyocr.Reader(codes, gpu=GPU_AVAILABLE, verbose=False)
            except Exception as exc:
                raise OCRError(f"EasyOCR could not load its {lang_name} model ({type(exc).__name__}). "
                               "The first use downloads the model, so Colab needs internet access. "
                               "Try the Tesseract engine instead.")
        return _EASY_READERS[key]


def run_tesseract(img, lang_name):
    """Run Tesseract. Returns (lines, mean confidence 0-100 or None).
    Each line is a dict: text, top, height, left, par (paragraph id)."""
    if not tesseract_ready(lang_name):
        raise OCRError(f"Tesseract language data for {lang_name} is not installed. "
                       "Add it in Cell 2 (package tesseract-ocr-xxx) or use EasyOCR.")
    code = LANGUAGES[lang_name]["tess"]
    lang_arg = code if (code == "eng" or "eng" not in installed_tesseract_langs()) else f"{code}+eng"
    data = pytesseract.image_to_data(img, lang=lang_arg, config="--oem 3 --psm 3",
                                     output_type=Output.DICT, timeout=180)
    grouped, confs = {}, []
    for i in range(len(data["text"])):
        word = (data["text"][i] or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if not word or conf < 0:
            continue
        key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
        top, left = int(data["top"][i]), int(data["left"][i])
        bottom = top + int(data["height"][i])
        g = grouped.setdefault(key, {"words": [], "top": top, "bottom": bottom, "left": left,
                                     "par": (key[0], key[1])})
        g["words"].append(word)
        g["top"], g["bottom"], g["left"] = min(g["top"], top), max(g["bottom"], bottom), min(g["left"], left)
        confs.append(conf)
    lines = [{"text": " ".join(g["words"]), "top": g["top"], "height": g["bottom"] - g["top"],
              "left": g["left"], "par": g["par"]} for g in grouped.values()]   # Tesseract's own reading order
    return lines, (sum(confs) / len(confs) if confs else None)


def _group_easyocr_boxes(items, rtl=False):
    """EasyOCR returns loose text boxes. Merge boxes on the same row into lines and detect paragraphs."""
    if not items:
        return []
    rows = []
    for it in sorted(items, key=lambda b: (b["top"], b["left"])):
        placed = False
        for row in reversed(rows[-3:]):
            overlap = min(row["bottom"], it["bottom"]) - max(row["top"], it["top"])
            smaller = min(row["bottom"] - row["top"], it["bottom"] - it["top"])
            if smaller > 0 and overlap > 0.5 * smaller:
                row["items"].append(it)
                row["top"], row["bottom"] = min(row["top"], it["top"]), max(row["bottom"], it["bottom"])
                placed = True
                break
        if not placed:
            rows.append({"items": [it], "top": it["top"], "bottom": it["bottom"]})
    rows.sort(key=lambda r: r["top"])
    typical = median([max(1, r["bottom"] - r["top"]) for r in rows])
    lines, par, prev_bottom = [], 0, None
    for row in rows:
        ordered = sorted(row["items"], key=lambda b: b["left"], reverse=rtl)
        if prev_bottom is not None and row["top"] - prev_bottom > 0.9 * typical:
            par += 1
        lines.append({"text": " ".join(b["text"] for b in ordered), "top": row["top"],
                      "height": row["bottom"] - row["top"], "left": min(b["left"] for b in ordered), "par": par})
        prev_bottom = row["bottom"]
    return lines


def run_easyocr(img, lang_name):
    """Run EasyOCR. Returns (lines, mean confidence 0-100 or None)."""
    reader = get_easyocr_reader(lang_name)
    results = reader.readtext(np.array(img))
    items, confs = [], []
    for bbox, text, conf in results:
        text = (text or "").strip()
        if not text:
            continue
        xs, ys = [p[0] for p in bbox], [p[1] for p in bbox]
        items.append({"text": text, "left": min(xs), "top": min(ys), "bottom": max(ys)})
        confs.append(float(conf) * 100.0)
    lines = _group_easyocr_boxes(items, rtl=lang_name in RTL_LANGUAGES)
    return lines, (sum(confs) / len(confs) if confs else None)


_BULLET_RE = re.compile(r"^[\u2022\u25CF\u25AA\u25E6\u00B7\*\u2013\u2014-]\s+")


def format_lines(lines, mode):
    """Turn recognised lines into text.
    Simple OCR: one text line per recognised line.
    Formatted OCR: blank line between paragraphs, blank lines around probable headings
    (large, short lines), and bullet symbols normalised to '- '."""
    if not lines:
        return ""
    if not str(mode).startswith("Formatted"):
        return "\n".join(l["text"] for l in lines)
    typical = median([max(1, l["height"]) for l in lines])
    out, prev_par = [], None
    for l in lines:
        text = _BULLET_RE.sub("- ", l["text"])
        heading = (l["height"] >= 1.35 * typical and len(text.split()) <= 10
                   and not text.rstrip().endswith((".", ",", ";")))
        if prev_par is not None and l["par"] != prev_par and out and out[-1] != "":
            out.append("")
        if heading and out and out[-1] != "":
            out.append("")
        out.append(text)
        if heading:
            out.append("")
        prev_par = l["par"]
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def _attempt(name, img, lang, mode):
    lines, conf = run_tesseract(img, lang) if name == "Tesseract" else run_easyocr(img, lang)
    return {"text": format_lines(lines, mode), "confidence": conf, "engine": name, "note": ""}


def run_ocr(img, engine, lang, mode):
    """Recognise text in a PIL image. Returns dict(text, confidence, engine, note).
    'Automatic' = Tesseract first; if the result is weak or empty, EasyOCR is tried and the better result wins."""
    with OCR_LOCK:
        if engine in EXTERNAL_ENGINES:
            return EXTERNAL_ENGINES[engine]["run"](img, lang, mode)
        if engine.startswith("Tesseract"):
            return _attempt("Tesseract", img, lang, mode)
        if engine.startswith("EasyOCR"):
            return _attempt("EasyOCR", img, lang, mode)
        candidates, errors = [], []
        if tesseract_ready(lang):
            try:
                first = _attempt("Tesseract", img, lang, mode)
                if first["text"].strip() and (first["confidence"] or 0) >= CONFIG["AUTO_CONFIDENCE_THRESHOLD"]:
                    return first
                candidates.append(first)
            except OCRError as exc:
                errors.append(str(exc))
            except Exception as exc:
                errors.append(f"Tesseract failed ({type(exc).__name__}).")
        else:
            errors.append(f"Tesseract data for {lang} is not installed.")
        try:
            candidates.append(_attempt("EasyOCR", img, lang, mode))
        except OCRError as exc:
            errors.append(str(exc))
        except Exception as exc:
            errors.append(f"EasyOCR failed ({type(exc).__name__}).")
        if not candidates:
            raise OCRError(" ".join(errors) or "No OCR engine is available.")
        best = max(candidates, key=lambda c: (bool(c["text"].strip()), c["confidence"] or 0))
        if len(candidates) > 1:
            best["note"] = "Automatic mode compared both engines."
        return best


def precheck_engine(engine, lang):
    """Return a plain-language problem description before a long job starts, or None if all is well."""
    if engine in EXTERNAL_ENGINES:
        return EXTERNAL_ENGINES[engine]["precheck"](lang)
    if engine.startswith("Tesseract") and not tesseract_ready(lang):
        return (f"Tesseract language data for {lang} is not installed "
                f"(installed: {', '.join(sorted(installed_tesseract_langs())) or 'none'}).")
    if engine.startswith("EasyOCR"):
        try:
            get_easyocr_reader(lang)
        except OCRError as exc:
            return str(exc)
    if engine.startswith("Auto") and not tesseract_ready(lang) and not EASYOCR_IMPORTED:
        return f"No OCR engine can read {lang}: Tesseract data is missing and EasyOCR is not installed."
    return None


def make_record(file, page=1, kind="image", text="", status="Success", confidence=None,
                engine="", method="", message="", seconds=0.0):
    """One result row = one image or one PDF page. Every module and exporter uses this same shape."""
    return {"file": file, "page": page, "kind": kind, "text": text, "status": status,
            "confidence": confidence, "engine": engine, "method": method,
            "message": message, "seconds": float(seconds)}


def record_label(r):
    """Human-readable name of a result row, e.g. 'scan.pdf — page 3'."""
    if r.get("kind") == "pdf" and r.get("page") is not None:
        return f"{r['file']} — page {r['page']}"
    return r["file"]


def normalize_paths(files):
    """Gradio can hand us None, one path, or a list of paths/objects. Always return a clean list of paths."""
    if files is None:
        return []
    if not isinstance(files, (list, tuple)):
        files = [files]
    out = []
    for f in files:
        p = f if isinstance(f, str) else getattr(f, "name", None)
        if p:
            out.append(str(p))
    return out


def validate_upload(path, kind):
    """Check size, extension AND real file content. Raises OCRError with a clear message when something is wrong."""
    p = Path(path)
    if not p.is_file():
        raise OCRError("The file could not be found.")
    size_mb = p.stat().st_size / (1024 * 1024)
    if size_mb > CONFIG["MAX_FILE_MB"]:
        raise OCRError(f"The file is {size_mb:.1f} MB; the limit is {CONFIG['MAX_FILE_MB']} MB.")
    if size_mb == 0:
        raise OCRError("The file is empty.")
    ext = p.suffix.lower()
    allowed = IMAGE_EXTENSIONS if kind == "image" else PDF_EXTENSIONS
    if ext not in allowed:
        raise OCRError(f"'{ext or 'no extension'}' is not supported here. Allowed: {', '.join(sorted(allowed))}.")
    if kind == "image":
        try:
            with Image.open(p) as im:
                fmt = im.format
                im.verify()
        except Exception:
            raise OCRError("The file is not a valid image (it may be damaged or renamed from another type).")
        if fmt not in ALLOWED_IMAGE_FORMATS:
            raise OCRError(f"The file content is '{fmt}', which is not a supported image type.")
    else:
        with open(p, "rb") as fh:
            if b"%PDF-" not in fh.read(1024):
                raise OCRError("The file is not a real PDF (it may be damaged or renamed from another type).")


def unique_names(paths):
    """Display names for a list of paths. Two uploads called 'scan.png' become 'scan.png' and 'scan (2).png'."""
    seen, out = {}, []
    for p in paths:
        base = Path(p).name
        seen[base] = seen.get(base, 0) + 1
        out.append(base if seen[base] == 1 else f"{Path(base).stem} ({seen[base]}){Path(base).suffix}")
    return out


def ocr_single_file(path, engine, lang, mode, enh_opts, display_name=None):
    """Full pipeline for one image: validate -> load -> enhance -> OCR. Never raises; returns a record."""
    name = display_name or Path(path).name
    t0 = time.time()
    try:
        validate_upload(path, "image")
        img, frames = load_image_safely(path)
        prepared = enhance_image(img, enh_opts)
        res = run_ocr(prepared, engine, lang, mode)
        notes = [res["note"]] if res["note"] else []
        if frames > 1:
            notes.append(f"Multi-frame file: only the first of {frames} frames was processed.")
        status = "Success" if res["text"].strip() else "No text found"
        if status == "No text found":
            notes.append("No text was detected. Try other enhancement options or another engine.")
        return make_record(name, 1, "image", res["text"], status, res["confidence"], res["engine"],
                           "OCR", " ".join(notes), time.time() - t0)
    except OCRError as exc:
        return make_record(name, 1, "image", "", "Failed", None, "", "", str(exc), time.time() - t0)
    except Exception as exc:
        log.warning("Unexpected error while processing a file: %s", type(exc).__name__)
        return make_record(name, 1, "image", "", "Failed", None, "", "",
                           f"Unexpected error ({type(exc).__name__}). The file was skipped.", time.time() - t0)
    finally:
        gc.collect()
