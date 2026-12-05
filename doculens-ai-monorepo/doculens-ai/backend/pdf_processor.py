"""DocuLens PDF processing, batch helpers and exports (TXT, DOCX, PDF, XLSX).

Extracted from the Colab notebook (cells 8-10) with the logic unchanged.
"""
import re, gc, time, uuid, glob, datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from PIL import Image
try:
    import pymupdf as fitz          # newer PyMuPDF name
except ImportError:
    import fitz                     # older name

from docx import Document
from docx.shared import Pt
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from ocr_engine import (APP_NAME, CONFIG, EXPORT_DIR, OCRError, enhance_image, log, make_record,
                        ocr_single_file, record_label, run_ocr, unique_names, validate_upload)

def process_images_batch(paths, engine, lang, mode, enh_opts, progress_cb=None):
    """Process images one after another. A failure in one file never stops the batch.
    progress_cb(done, total, description) is called so the UI can show progress."""
    records = []
    total = len(paths)
    names = unique_names(paths)
    for i, path in enumerate(paths):
        if progress_cb:
            progress_cb(i, total, f"Processing {names[i]} ({i + 1}/{total})")
        records.append(ocr_single_file(path, engine, lang, mode, enh_opts, names[i]))
    if progress_cb:
        progress_cb(total, total, "Finished")
    return records


def render_pdf_page(page):
    """Turn one PDF page into a PIL image for OCR (size-capped to protect memory)."""
    rect = page.rect
    scale = min(CONFIG["PDF_RENDER_DPI"] / 72.0, CONFIG["MAX_RENDER_SIDE"] / max(rect.width, rect.height, 1))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)


def _embedded_text(page, mode):
    """Read the PDF's own text layer. Formatted mode keeps blocks (paragraphs) apart with blank lines."""
    if str(mode).startswith("Formatted"):
        blocks = page.get_text("blocks", sort=True)
        parts = [b[4].strip() for b in blocks if len(b) > 6 and b[6] == 0 and b[4].strip()]
        return "\n\n".join(parts)
    return page.get_text("text").strip()


def process_pdf_file(path, engine, lang, mode, enh_opts, force_ocr=False, progress_cb=None, display_name=None):
    """Process one PDF page by page. Pages with a real text layer are read directly (fast and exact);
    pages without one (scans) are rendered and sent through OCR. Returns a list of page records."""
    name = display_name or Path(path).name
    try:
        validate_upload(path, "pdf")
        doc = fitz.open(path)
    except OCRError as exc:
        return [make_record(name, None, "pdf", "", "Failed", None, "", "", str(exc))]
    except Exception as exc:
        return [make_record(name, None, "pdf", "", "Failed", None, "", "",
                            f"The PDF could not be opened ({type(exc).__name__}).")]
    records = []
    try:
        if doc.needs_pass:
            return [make_record(name, None, "pdf", "", "Failed", None, "", "", "The PDF is password-protected.")]
        n = doc.page_count
        if n == 0:
            return [make_record(name, None, "pdf", "", "Failed", None, "", "", "The PDF has no pages.")]
        if n > CONFIG["MAX_PDF_PAGES"]:
            return [make_record(name, None, "pdf", "", "Failed", None, "", "",
                                f"The PDF has {n} pages; the limit is {CONFIG['MAX_PDF_PAGES']}.")]
        for i in range(n):
            t0 = time.time()
            if progress_cb:
                progress_cb(i, n, f"{name}: page {i + 1}/{n}")
            try:
                page = doc[i]
                embedded = "" if force_ocr else _embedded_text(page, mode)
                if len(embedded) >= CONFIG["PDF_TEXT_MIN_CHARS"]:
                    records.append(make_record(name, i + 1, "pdf", embedded, "Success", None,
                                               "PDF text layer", "Embedded text", "", time.time() - t0))
                else:
                    img = enhance_image(render_pdf_page(page), enh_opts)
                    res = run_ocr(img, engine, lang, mode)
                    status = "Success" if res["text"].strip() else "No text found"
                    records.append(make_record(name, i + 1, "pdf", res["text"], status, res["confidence"],
                                               res["engine"], "OCR (scanned page)", res["note"], time.time() - t0))
            except OCRError as exc:
                records.append(make_record(name, i + 1, "pdf", "", "Failed", None, "", "", str(exc), time.time() - t0))
            except Exception as exc:
                log.warning("Unexpected PDF page error: %s", type(exc).__name__)
                records.append(make_record(name, i + 1, "pdf", "", "Failed", None, "", "",
                                           f"Unexpected error ({type(exc).__name__}) on this page.", time.time() - t0))
            gc.collect()
        return records
    finally:
        doc.close()


def process_pdfs(paths, engine, lang, mode, enh_opts, force_ocr=False, progress_cb=None):
    """Process several PDFs; one broken PDF never stops the others."""
    records = []
    total = len(paths)
    names = unique_names(paths)
    for i, path in enumerate(paths):
        def inner(done, n, desc, _i=i):
            if progress_cb:
                progress_cb(_i + done / max(n, 1), total, desc)
        records.extend(process_pdf_file(path, engine, lang, mode, enh_opts, force_ocr, inner, names[i]))
    if progress_cb:
        progress_cb(total, total, "Finished")
    return records


_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean(text):
    """Remove control characters that Word/Excel files cannot store."""
    return _CONTROL_CHARS.sub("", text or "")


def _now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def cleanup_old_exports():
    """Delete exported files older than CONFIG['EXPORT_MAX_AGE_MIN'] minutes."""
    cutoff = time.time() - CONFIG["EXPORT_MAX_AGE_MIN"] * 60
    for p in EXPORT_DIR.glob("*"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
        except OSError:
            pass


def _export_path(stem, ext):
    cleanup_old_exports()
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(stem).stem)[:40].strip("_") or "export"
    return EXPORT_DIR / f"{safe}_{datetime.datetime.now():%Y%m%d_%H%M%S}_{uuid.uuid4().hex[:4]}.{ext}"


def _status_text(r):
    return r["status"] if r["status"] == "Success" else f"{r['status']}: {r['message']}".strip(": ")


def export_txt(records, title, stem):
    path = _export_path(stem, "txt")
    lines = [title, f"Generated: {_now()}", ""]
    for r in records:
        lines += ["=" * 70, record_label(r)]
        if r["status"] != "Success":
            lines.append(f"[{_status_text(r)}]")
        lines += ["=" * 70, _clean(r["text"]), ""]
    path.write_text("\n".join(lines), encoding="utf-8")
    return str(path)


def export_docx(records, title, stem):
    path = _export_path(stem, "docx")
    doc = Document()
    doc.styles["Normal"].font.size = Pt(11)
    doc.add_heading(title, level=0)
    doc.add_paragraph(f"Extraction date and time: {_now()}")
    for r in records:
        doc.add_heading(record_label(r), level=2)
        meta = f"Original filename: {r['file']}"
        if r.get("page") is not None and r.get("kind") == "pdf":
            meta += f" | Page: {r['page']}"
        doc.add_paragraph(meta)
        if r["status"] != "Success":
            doc.add_paragraph(f"Status: {_status_text(r)}")
        for line in _clean(r["text"]).split("\n"):
            doc.add_paragraph(line)
    doc.save(str(path))
    return str(path)


def export_xlsx(records, title, stem):
    path = _export_path(stem, "xlsx")
    wb = Workbook()
    ws = wb.active
    ws.title = "Results"
    ws.append(["File Name", "Page Number", "Extracted Text", "Status"])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="1D4ED8")
    for r in records:
        text = _clean(r["text"])
        if len(text) > 32000:                                  # Excel's cell limit is 32,767 characters
            text = text[:32000] + "\n[... truncated for Excel; use DOCX or TXT for the full text]"
        ws.append([r["file"], r["page"] if r["page"] is not None else "", text, _status_text(r)])
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    for col, width in zip("ABCD", (32, 14, 90, 34)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    wb.save(str(path))
    return str(path)


# ---- PDF export fonts: DejaVu covers Latin/Cyrillic/Greek; Noto fonts cover Bengali, Devanagari, Arabic ----
_PDF_FONTS = {}
_PDF_FONT_PATTERNS = {"latin": "DejaVuSans.ttf", "bengali": "NotoSansBengali-Regular.ttf",
                      "devanagari": "NotoSansDevanagari-Regular.ttf", "arabic": "NotoSansArabic-Regular.ttf"}


def _register_pdf_fonts():
    if _PDF_FONTS:
        return
    for key, filename in _PDF_FONT_PATTERNS.items():
        found = glob.glob(f"/usr/share/fonts/**/{filename}", recursive=True)
        if found:
            try:
                pdfmetrics.registerFont(TTFont(f"DL-{key}", found[0]))
                _PDF_FONTS[key] = f"DL-{key}"
            except Exception:
                pass


def _font_for(text):
    if re.search(r"[\u0980-\u09FF]", text) and "bengali" in _PDF_FONTS:
        return _PDF_FONTS["bengali"]
    if re.search(r"[\u0900-\u097F]", text) and "devanagari" in _PDF_FONTS:
        return _PDF_FONTS["devanagari"]
    if re.search(r"[\u0600-\u06FF\u0750-\u077F]", text) and "arabic" in _PDF_FONTS:
        return _PDF_FONTS["arabic"]
    return _PDF_FONTS.get("latin", "Helvetica")


_STYLE_CACHE = {}


def _style(text, size=10):
    font = _font_for(text)
    key = (font, size)
    if key not in _STYLE_CACHE:
        _STYLE_CACHE[key] = ParagraphStyle(f"s{len(_STYLE_CACHE)}", fontName=font, fontSize=size, leading=size * 1.4)
    return _STYLE_CACHE[key]


def _pdf_footer(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica", 8)
    canvas.drawString(18 * mm, 10 * mm, f"{APP_NAME}  |  page {doc.page}")
    canvas.restoreState()


def export_pdf(records, title, stem):
    _register_pdf_fonts()
    path = _export_path(stem, "pdf")
    doc = SimpleDocTemplate(str(path), pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
                            topMargin=18 * mm, bottomMargin=18 * mm, title=title)
    story = [Paragraph(xml_escape(title), _style(title, 18)), Spacer(1, 4),
             Paragraph(xml_escape(f"Extraction date and time: {_now()}"), _style("x", 9)), Spacer(1, 10)]
    for r in records:
        label = record_label(r)
        story += [Spacer(1, 8), Paragraph(xml_escape(f"Original filename: {label}"), _style(label, 12)), Spacer(1, 3)]
        if r["status"] != "Success":
            story.append(Paragraph(xml_escape(f"Status: {_status_text(r)}"), _style("x", 9)))
        for line in _clean(r["text"]).split("\n"):
            if line.strip():
                story.append(Paragraph(xml_escape(line), _style(line, 10)))
            else:
                story.append(Spacer(1, 6))
    doc.build(story, onFirstPage=_pdf_footer, onLaterPages=_pdf_footer)
    return str(path)


def export_records(records, fmt, title="DocuLens Export", stem="doculens"):
    """Export result records to the chosen format. Returns the file path."""
    if not records:
        raise OCRError("There is nothing to export yet.")
    fn = {"TXT": export_txt, "DOCX": export_docx, "PDF": export_pdf, "XLSX": export_xlsx}.get(fmt)
    if fn is None:
        raise OCRError(f"Unknown export format: {fmt}")
    return fn(records, title, stem)
