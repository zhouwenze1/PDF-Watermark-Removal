"""
PDF Watermark Removal Tool

Combines two approaches:
  1. Fitz Direct  — direct PDF manipulation (annotations, XObject, redact, text keywords)
  2. OpenCV Raster — render pages to images, colour-based masking, recompile PDF

All parameters and worker count are configurable via the web UI.
"""

import os
import uuid
import shutil
import time
import multiprocessing as mp
from concurrent.futures import ThreadPoolExecutor, as_completed

import fitz
import cv2
import numpy as np
from PIL import Image
from flask import Flask, render_template, request, send_file, jsonify

# ── App setup ────────────────────────────────────────────────
app = Flask(__name__)
app.secret_key = "pdf-watermark-removal-secret"

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
OUTPUT_DIR = os.path.join(BASE_DIR, "output")
TEMP_DIR = os.path.join(BASE_DIR, "temp")

for d in (UPLOAD_DIR, OUTPUT_DIR, TEMP_DIR):
    os.makedirs(d, exist_ok=True)

ALLOWED_EXTENSIONS = {"pdf"}
CPU_COUNT = mp.cpu_count()


# ── Helpers ──────────────────────────────────────────────────
def allowed_file(name):
    return "." in name and name.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def job_id():
    return uuid.uuid4().hex[:12]


# ── Method 1 — Fitz Direct PDF manipulation ──────────────────
def remove_watermark_fitz(input_path, output_path, params):
    """
    Process pages sequentially (PyMuPDF Document is not thread-safe for writes).
    Returns (modified, total_pages).
    """
    doc = fitz.open(input_path)
    total = doc.page_count
    modified = False

    remove_annots = params.get("remove_annotations", True)
    xobject_prefix = params.get("xobject_prefix", "").strip()
    cover_rect_str = params.get("cover_top_rect", "").strip()
    cover_color_str = params.get("cover_color", "1,1,1").strip()
    keywords_str = params.get("text_keywords", "").strip()

    # Parse cover colour
    try:
        cp = [float(x) for x in cover_color_str.replace(",", " ").split()]
        cover_color = tuple(cp[:3]) if len(cp) >= 3 else (1, 1, 1)
    except Exception:
        cover_color = (1, 1, 1)

    # Parse cover rectangle
    have_cover = False
    cover_rect = None
    if cover_rect_str:
        try:
            parts = [float(x) for x in cover_rect_str.replace(",", " ").split()]
            if len(parts) == 4:
                cover_rect = fitz.Rect(*parts)
                have_cover = True
        except Exception:
            pass

    # Parse keywords
    keywords = [k.strip() for k in keywords_str.split(",") if k.strip()] if keywords_str else []

    for page_num in range(total):
        page = doc[page_num]
        page_modified = False

        # 1. Remove annotations
        if remove_annots:
            annots = list(page.annots()) if page.annots() else []
            if annots:
                for a in annots:
                    page.delete_annot(a)
                page_modified = True

        # 2. Remove XObject references by prefix
        if xobject_prefix:
            page_xref = page.xref
            for img in page.get_images(full=True):
                name = img[7]
                if name and name.startswith(xobject_prefix):
                    try:
                        doc.xref_set_key(page_xref, f"/Resources/XObject/{name}", "null")
                        page_modified = True
                    except Exception:
                        pass

        # 3. Cover area with redact annotation
        if have_cover:
            page.add_redact_annot(cover_rect, fill=cover_color)
            page_modified = True

        # 4. Remove text by keywords via redact
        if keywords:
            for w in page.get_text("words"):
                text = w[4]
                if any(kw.lower() in text.lower() for kw in keywords):
                    page.add_redact_annot(fitz.Rect(w[0], w[1], w[2], w[3]), fill=cover_color)
                    page_modified = True

        if page_modified:
            page.apply_redactions()
            modified = True

    doc.save(output_path, garbage=3, deflate=True)
    doc.close()
    return modified, total


# ── Method 2 — OpenCV Raster-based watermark removal ────────
def _process_page_opencv(page_num, pdf_path, temp_dir, params):
    """Render one page > colour-mask > save image. Thread-safe (opens its own doc)."""
    doc = fitz.open(pdf_path)
    page = doc[page_num]

    dpi = int(params.get("dpi", 300))
    img_format = params.get("image_format", "JPEG").upper()
    quality = int(params.get("jpeg_quality", 95))

    try:
        lower = np.array([int(x) for x in params.get("hsv_lower", "160,160,160").replace(",", " ").split()[:3]])
        upper = np.array([int(x) for x in params.get("hsv_upper", "255,255,255").replace(",", " ").split()[:3]])
    except Exception:
        lower = np.array([160, 160, 160])
        upper = np.array([255, 255, 255])

    blur_ksize = int(params.get("gaussian_blur", 1))

    # Render
    scale = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale))
    doc.close()

    ext = ".jpg" if img_format == "JPEG" else ".png"
    img_path = os.path.join(temp_dir, f"page_{page_num + 1}{ext}")

    if img_format == "JPEG":
        Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(
            img_path, "JPEG", quality=quality, optimize=True
        )
    else:
        pix.save(img_path)

    # Colour-based masking
    img_cv = cv2.imread(img_path)
    if img_cv is not None:
        mask = cv2.inRange(img_cv, lower, upper)
        if blur_ksize > 0 and blur_ksize % 2 == 1:
            mask = cv2.GaussianBlur(mask, (blur_ksize, blur_ksize), 0)
        img_cv[mask > 0] = [255, 255, 255]
        cv2.imwrite(img_path, img_cv)

    return img_path


def _images_to_pdf(image_paths, output_path, pw=595.28, ph=841.89):
    doc = fitz.open()
    for p in image_paths:
        page = doc.new_page(width=pw, height=ph)
        page.insert_image(page.rect, filename=p, keep_proportion=True)
    doc.save(output_path, garbage=4, deflate=True)
    doc.close()


def remove_watermark_opencv(input_path, output_path, params, workers=None):
    """Raster-based pipeline. Fully parallelisable per page."""
    jid = job_id()
    temp_dir = os.path.join(TEMP_DIR, jid)
    os.makedirs(temp_dir, exist_ok=True)

    doc = fitz.open(input_path)
    total = doc.page_count
    doc.close()

    if workers is None or workers < 1:
        workers = min(CPU_COUNT, total) if total > 1 else 1
    workers = min(workers, total)

    image_paths = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        fut_map = {pool.submit(_process_page_opencv, i, input_path, temp_dir, params): i for i in range(total)}
        for f in as_completed(fut_map):
            image_paths.append(f.result())

    # Sort by page number
    image_paths.sort(key=lambda p: int(os.path.basename(p).split("_")[1].split(".")[0]))

    _images_to_pdf(image_paths, output_path)

    # Cleanup temp images
    shutil.rmtree(temp_dir, ignore_errors=True)
    return True, total


# ── API Routes ──────────────────────────────────────────────
@app.route("/")
def index():
    return render_template("index.html", cpu_count=CPU_COUNT)


@app.route("/upload", methods=["POST"])
def upload_file():
    if "file" not in request.files:
        return jsonify({"error": "没有上传文件"}), 400
    f = request.files["file"]
    if f.filename == "" or not allowed_file(f.filename):
        return jsonify({"error": "仅支持 PDF 文件"}), 400

    jid = job_id()
    ext = os.path.splitext(f.filename)[1].lower() or ".pdf"
    save_path = os.path.join(UPLOAD_DIR, f"{jid}{ext}")
    f.save(save_path)

    return jsonify({
        "job_id": jid,
        "original_name": f.filename,
        "filepath": save_path.replace("\\", "/"),
        "size": os.path.getsize(save_path),
    })


@app.route("/process", methods=["POST"])
def process():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"error": "无效请求数据"}), 400

    filepath = data.get("filepath", "")
    method = data.get("method", "fitz_direct")
    workers = int(data.get("workers", CPU_COUNT))
    params = data.get("params", {})

    if not os.path.exists(filepath):
        return jsonify({"error": "文件不存在，请重新上传"}), 400

    jid = job_id()
    output_path = os.path.join(OUTPUT_DIR, f"{jid}.pdf")
    start = time.time()

    try:
        if method == "fitz_direct":
            modified, total = remove_watermark_fitz(filepath, output_path, params)
            elapsed = round(time.time() - start, 2)
            return jsonify({
                "success": True,
                "modified": modified,
                "total_pages": total,
                "method": "fitz_direct",
                "download_url": f"/download/{jid}",
                "job_id": jid,
                "elapsed": elapsed,
            })

        elif method == "opencv_raster":
            success, total = remove_watermark_opencv(filepath, output_path, params, workers)
            elapsed = round(time.time() - start, 2)
            return jsonify({
                "success": success,
                "total_pages": total,
                "method": "opencv_raster",
                "download_url": f"/download/{jid}",
                "job_id": jid,
                "elapsed": elapsed,
            })

        else:
            return jsonify({"error": f"未知方法: {method}"}), 400

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/download/<jid>")
def download(jid):
    p = os.path.join(OUTPUT_DIR, f"{jid}.pdf")
    if not os.path.exists(p):
        return jsonify({"error": "文件已过期或不存在"}), 404
    return send_file(p, as_attachment=True, download_name="watermark_removed.pdf")


@app.route("/fileinfo/<jid>")
def file_info(jid):
    """Return original filename for a given job id."""
    for fname in os.listdir(UPLOAD_DIR):
        if fname.startswith(jid):
            return jsonify({"original_name": fname[len(jid) + 1:] if len(fname) > len(jid) + 1 else fname})
    return jsonify({"original_name": "unknown.pdf"})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(debug=True, port=port)
