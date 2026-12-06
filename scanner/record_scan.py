"""
record_scan.py - OPTIONAL add-on: vaccination-record scanning of one official certificate page
(BAG form, "Basisimpfungen" / "Andere Impfungen"), cell by cell.

  python record_scan.py photo.jpg       -> {"vaccination_record_scan": {...}} as JSON

In your own code:
  from record_scan import scan_record
  result = scan_record("photo.jpg")

This is opt-in. It runs only when it is called; vaccination_reader.read() and the app's /api/scan are
not changed and never call it. It uses the helpers of booklet_scanner.py and certificate_reader.py
(OCR, photo turning, table lines, second reader) without changing them.

What it does, once per photo, on a working copy (the photo file is never changed):
  1. find the four outer corners of the page; correct perspective and rotation. If the corners are not
     found with confidence, it says so and reads nothing (no misleading result).
  2. find the table and its template; read the slanted component headings from the page, left to right.
     Handwritten headings are kept as read; a column without a heading gets no invented name.
  3. split the table into rows and cells along its printed lines; keep handwritten marks, drop printed
     lines, shading, stamps and the written dates.
  4. per row: vaccine name, manufacturer, lot number, date, the components with an X.
  5. a faint mark, a mark across a cell border, an unreadable field -> flagged for review, never guessed.
  6. dates as written; an ISO date only when day, month and year are clearly readable and an
     independent second reader reads the same date.
  7. nothing outside the table is reported (no names, addresses, birth dates, stamps, signatures).
     No medical advice.
"""
import json
import re
import sys
from datetime import date

import numpy as np

import booklet_scanner as bs
import certificate_reader as cr

TEMPLATES = {"basis": "Basic vaccinations", "other": "Other vaccinations"}

# Page corners: a candidate is a convex quadrilateral that covers at least MIN_PAGE of the photo, keeps
# CORNER_MARGIN away from the photo border (a page that runs off the photo has no visible corner) and has
# angles near 90 degrees. Two independent detections must agree within CORNER_AGREE of the diagonal.
MIN_PAGE = 0.20
CORNER_MARGIN = 0.005
ANGLE_RANGE = (60, 120)
CORNER_AGREE = 0.04
OUT_EDGE = bs.MAX_EDGE                    # long edge of the rectified working copy

HEADING_ANGLES = (55, 60, 65)             # tried when the slant of the heading stripes cannot be measured
FAINT_INK = 72                            # ink of a mark (90th percentile) below this: faint. Pen marks on the
                                          # test photos measure 78-170, leftovers of printed lines 47-75
SPLIT_SHARE = 0.20                        # a mark with this share in a second cell lies on the border
LOT_WORDS = re.compile(r"^(?:lot(?:[\s.\-]*nr)?|ch(?:arge)?(?:[\s.\-]*b)?|n[°o'’]?\s*de\s*lot|n[°o]?\s*lotto)"
                       r"[\s.:\-]*", re.I)
LOT_CODE = re.compile(r"^(?=[A-Z0-9\-]*\d)(?=[A-Z0-9\-]*[A-Z0-9]{2})[A-Z0-9][A-Z0-9\-]{3,15}$")
MANUFACTURERS = ("gsk", "glaxosmithkline", "pfizer", "biontech", "moderna", "msd", "merck", "sanofi",
                 "pasteur", "takeda", "bavarian nordic", "seqirus", "valneva", "novavax", "janssen",
                 "astrazeneca", "berna", "crucell", "novartis", "wyeth", "baxter", "chiron", "mérieux",
                 "merieux", "emergent", "biogen", "sinergium")


def _result(template="unknown", rectified=False, rows=(), warnings=()):
    return {"vaccination_record_scan": {"template": template, "document_rectified": rectified,
                                        "rows": list(rows), "warnings": list(warnings)}}


# ---------------------------------------------------------------------------
# 1. The four corners of the page, and the rectified working copy
# ---------------------------------------------------------------------------
def order_corners(points):
    """-> top-left, top-right, bottom-right, bottom-left"""
    p = np.asarray(points, dtype=np.float32).reshape(4, 2)
    s, d = p.sum(axis=1), np.diff(p, axis=1).ravel()
    return np.array([p[s.argmin()], p[d.argmin()], p[s.argmax()], p[d.argmax()]], dtype=np.float32)


def _plausible(quad, width, height):
    import cv2
    if quad is None or not cv2.isContourConvex(quad.reshape(-1, 1, 2).astype(np.int32)):
        return False
    if cv2.contourArea(quad) < MIN_PAGE * width * height:
        return False
    m = CORNER_MARGIN * max(width, height)
    if any(x < m or y < m or x > width - 1 - m or y > height - 1 - m for x, y in quad):
        return False                      # touches the photo border: the real corner is not visible
    for i in range(4):
        a, b, c = quad[i - 1], quad[i], quad[(i + 1) % 4]
        u, v = a - b, c - b
        cos = float(np.dot(u, v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-9))
        if not ANGLE_RANGE[0] <= np.degrees(np.arccos(np.clip(cos, -1, 1))) <= ANGLE_RANGE[1]:
            return False
    return True


def find_corners(rgb):
    """The page's four corners in the photo, or (None, reason). Two independent detections (edges, and
    light page against the background); a corner is only trusted when what is found is unambiguous."""
    import cv2
    height, width = rgb.shape[:2]
    scale = 800 / max(height, width)
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray = cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY), (5, 5), 0)
    edges = cv2.dilate(cv2.Canny(gray, 30, 90), np.ones((3, 3), np.uint8), iterations=2)
    _, light = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    light = cv2.morphologyEx(light, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    found = []
    for mask in (edges, light):
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            continue
        hull = cv2.convexHull(max(contours, key=cv2.contourArea))
        approx = cv2.approxPolyDP(hull, 0.02 * cv2.arcLength(hull, True), True)
        if len(approx) == 4:
            quad = order_corners(approx / scale)
            if _plausible(quad, width, height):
                found.append(quad)
    if not found:
        return None, ("The four corners of the document could not be identified. Please photograph the whole "
                      "page flat, with all four corners visible against a contrasting background.")
    if len(found) == 2:
        gap = float(np.max(np.linalg.norm(found[0] - found[1], axis=1)))
        if gap > CORNER_AGREE * np.hypot(width, height):
            return None, ("The corners of the document could not be identified with confidence (two "
                          "detections disagree). Please retake the photo against a plain background.")
        return (found[0] + found[1]) / 2, None
    return found[0], None


def rectify(rgb, quad):
    """Perspective-corrected copy of the page, long edge OUT_EDGE pixels."""
    import cv2
    from PIL import Image
    tl, tr, br, bl = quad
    w = max(np.linalg.norm(tr - tl), np.linalg.norm(br - bl))
    h = max(np.linalg.norm(bl - tl), np.linalg.norm(br - tr))
    k = OUT_EDGE / max(w, h)
    w, h = int(round(w * k)), int(round(h * k))
    m = cv2.getPerspectiveTransform(quad, np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]]))
    out = cv2.warpPerspective(rgb, m, (w, h), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)
    return Image.fromarray(out)


# ---------------------------------------------------------------------------
# 2. Table: lines, rows, columns, headings
# ---------------------------------------------------------------------------
def refine_grid(gray, grid, y_top, y_bottom):
    """Fit the 12 printed column borders more closely: the first estimate can be off by part of a column
    when its width is slightly wrong. Searches a small range of start and width around it."""
    first, width, tilt, y_mid = grid
    band = gray[int(y_top):int(y_bottom)].astype(np.int16)
    if band.shape[0] < 10:
        return grid
    prof = (np.abs(np.diff(band, axis=1)) > 25).mean(axis=0)
    best = None
    for w in np.arange(0.9 * width, 1.1 * width + 0.01, 0.25):
        for f in np.arange(first - 0.6 * width, first + 0.6 * width + 0.01, 0.5):
            idx = np.round(f + w * np.arange(cr.N_COLUMNS + 1)).astype(int)
            if idx[0] < 1 or idx[-1] >= len(prof) - 1:
                continue
            score = np.maximum(np.maximum(prof[idx - 1], prof[idx]), prof[idx + 1]).sum()
            if best is None or score > best[0]:
                best = (score, f, w)
    return grid if best is None else (best[1], best[2], tilt, y_mid)


def table_bottom(gray, grid, y_top, y_limit):
    """Where the printed column lines end (below them the page has other fields, e.g. personal data)."""
    first, width, tilt, y_mid = grid
    g = gray.astype(np.int16)
    w = g.shape[1]
    last, gap = y_top, 0
    for y in range(int(y_top), int(min(y_limit, g.shape[0] - 1))):
        hits = 0
        for k in range(cr.N_COLUMNS + 1):
            x = int(round(first + k * width + tilt * (y - y_mid)))
            if 2 <= x < w - 3 and np.abs(np.diff(g[y, x - 2:x + 3])).max() > 25:
                hits += 1
        if hits >= 0.5 * (cr.N_COLUMNS + 1):
            last, gap = y, 0
        else:
            gap += 1
            if gap > 12:
                break
    return last


def date_column_left(ink, date_hdr, y_top, y_bottom, step):
    """The printed vertical line left of the date column (between name and date)."""
    x_a, x_b = int(max(0, date_hdr["x1"] - 2.5 * step)), int(date_hdr["x1"])
    band = ink[int(y_top):int(y_bottom), x_a:x_b] > 18
    if band.size == 0:
        return date_hdr["x1"] - 0.3 * step
    prof = band.mean(axis=0)
    return x_a + int(prof.argmax()) if prof.max() > 0.5 else date_hdr["x1"] - 0.3 * step


def _rotate(rgb, angle):
    """Rotated copy (angle in degrees, counter-clockwise) on a white canvas, and the matrix back."""
    import cv2
    h, w = rgb.shape[:2]
    m = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1.0)
    cos, sin = abs(m[0, 0]), abs(m[0, 1])
    nw, nh = int(h * sin + w * cos), int(h * cos + w * sin)
    m[0, 2] += nw / 2 - w / 2
    m[1, 2] += nh / 2 - h / 2
    out = cv2.warpAffine(rgb, m, (nw, nh), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
    return out, cv2.invertAffineTransform(m)


def stripe_angle(crop, width):
    """Slant of the printed heading stripes in degrees (uphill to the right), or None. Measured from the
    long straight lines above the table, so the headings are read along the page's own slant."""
    import cv2
    gray = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY)
    found = cv2.HoughLinesP(cv2.Canny(gray, 40, 120), 1, np.pi / 360, threshold=40,
                            minLineLength=int(2 * width), maxLineGap=4)
    angles = []
    for x1, y1, x2, y2 in (found.reshape(-1, 4) if found is not None else []):
        a = np.degrees(np.arctan2(-(y2 - y1), x2 - x1)) % 180
        if 40 <= a <= 80:
            angles.append(a)
    return float(np.median(angles)) if len(angles) >= 3 else None


def read_headings(img, grid, table_top, y_from, x_from):
    """The slanted column headings, read from the page: {column index: (text, score)}. A heading belongs to
    the column whose slanted stripe it is written in. Columns without readable text are left out."""
    from PIL import Image
    first, width, tilt, y_mid = grid
    x_to = min(img.width, int(first + (cr.N_COLUMNS + 6) * width))
    box = (int(max(0, x_from)), int(max(0, y_from)), x_to, int(table_top + 4))
    if box[2] - box[0] < width or box[3] - box[1] < width:
        return {}
    crop = np.asarray(img.crop(box))
    measured = stripe_angle(crop, width)
    best = None
    for a in ([measured] if measured else HEADING_ANGLES):
        rotated, back = _rotate(crop, -a)                 # turn clockwise: uphill text becomes level
        pieces = bs.run_ocr(Image.fromarray(rotated))
        total = sum(p["score"] * len(p["text"]) for p in pieces)
        if best is None or total > best[0]:
            best = (total, a, pieces, back)
    _, a, pieces, back = best
    slope = np.tan(np.radians(a))
    found = {}
    for p in pieces:
        text = p["text"].strip()
        if not re.search(r"[A-Za-zÀ-ÿ]", text):
            continue                                      # '...' placeholders of the free columns
        ym = (p["y1"] + p["y2"]) / 2
        sx, sy = back @ np.array([p["x1"], ym, 1.0])      # the start of the text: its lower end on the page
        if not table_top - 2.5 * width <= sy + box[1] <= table_top + 0.5 * width:
            continue                                      # not a heading that starts at the table (e.g. title)
        mx, my = back @ np.array([(p["x1"] + p["x2"]) / 2, ym, 1.0])   # its middle: centre of the stripe
        mx, my = mx + box[0], my + box[1]
        x_top = mx - (table_top - my) / slope - width / 2 # follow the stripe down to the table: left border
        x_top -= tilt * (table_top - y_mid)
        k = int(round((x_top - first) / width))
        if 0 <= k < cr.N_COLUMNS:
            old = found.get(k)
            found[k] = (f"{old[0]} {text}", min(old[1], p["score"])) if old else (text, p["score"])
    return found


# ---------------------------------------------------------------------------
# 3. Marks in one row
# ---------------------------------------------------------------------------
def row_marks(ink, grid, band, mark_height, blank):
    """Handwritten marks between two row lines. Returns (marked column indices,
    [(column indices, reason)] for uncertain cells)."""
    import cv2
    first, width, tilt, y_mid = grid
    top, bottom = band
    y1, y2 = int(max(0, top)), int(min(ink.shape[0], bottom))
    x_a = int(max(0, first - 0.3 * width))
    x_b = int(min(ink.shape[1], first + (cr.N_COLUMNS + 0.3) * width))
    if y2 - y1 < 5 or x_b - x_a < width:
        return [], []
    patch = ink[y1:y2, x_a:x_b]
    dark = (patch > cr.INK_MIN).astype(np.uint8)
    for bx1, by1, bx2, by2 in blank:                      # written dates are not marks
        dark[max(0, int(by1) - y1):max(0, int(by2) - y1 + 1), max(0, int(bx1) - x_a):max(0, int(bx2) - x_a + 1)] = 0
    # printed lines and shading: long straight runs of ink
    horiz = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (int(width * 1.5), 1)))
    vert = cv2.morphologyEx(dark, cv2.MORPH_OPEN,
                            cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(8, int((bottom - top) * 0.6)))))
    marks = (dark & ~(horiz | vert).astype(bool)).astype(np.uint8)
    # removing a printed column line cuts a mark drawn across it in two: for grouping, put back the line
    # pixels that have mark ink right next to them on both sides (only where a mark crosses the line)
    left = np.zeros(marks.shape, bool)
    right = np.zeros(marks.shape, bool)
    for d in (1, 2, 3):
        left[:, d:] |= marks[:, :-d] > 0
        right[:, :-d] |= marks[:, d:] > 0
    bridge = (vert > 0) & left & right
    n, labels = cv2.connectedComponents((marks | bridge).astype(np.uint8), connectivity=8)
    edges = [first + k * width for k in range(cr.N_COLUMNS + 1)]
    marked, uncertain = set(), []
    for i in range(1, n):
        ys, xs = np.nonzero((labels == i) & (marks > 0))
        if len(xs) == 0:
            continue
        x, y = xs.min(), ys.min()
        w, h, area = xs.max() - x + 1, ys.max() - y + 1, len(xs)
        if area < 15 or h < max(5, 0.2 * mark_height) or h > 2.5 * mark_height:
            continue                                      # dust, or too tall to be a mark (writing)
        if w < max(4, 0.2 * mark_height) or h > 4 * w:
            continue                                      # leftover of a vertical printed line
        if w >= 0.9 * width and area < 0.2 * w * h and h < 0.6 * mark_height:
            continue                                      # leftover of a row line (low; a big thin X is tall)
        if h < 0.35 * w and h < 0.4 * mark_height:
            continue                                      # flat and low: leftover of a row line or shading
        page_x = xs + x_a - tilt * (ys + y1 - y_mid)      # straightened column position of every pixel
        share = {}
        for k in range(cr.N_COLUMNS):
            inside = np.count_nonzero((page_x >= edges[k]) & (page_x < edges[k + 1]))
            if inside:
                share[k] = inside / len(xs)
        outside = 1 - sum(share.values())
        if not share or outside > 0.5:
            continue                                      # mostly outside the grid (date or stamp area)
        strength = float(np.percentile(patch[ys, xs], 90))
        top_cut, bottom_cut = y == 0, y + h >= y2 - y1    # runs into the row line above or below
        main = max(share, key=share.get)
        if w > 1.3 * width:
            # several marks touching each other: every column holding a good part of the ink
            big = max(share.values())
            full = sorted(k for k, s in share.items() if s >= 0.5 * big)
            part = sorted(k for k, s in share.items() if SPLIT_SHARE * big <= s < 0.5 * big)
            marked.update(full)
            for k in part:
                uncertain.append(([k - 1, k] if k - 1 in full else [k, k + 1], "cell boundary"))
            continue
        cols = sorted(k for k, s in share.items() if s >= SPLIT_SHARE)
        if strength < FAINT_INK:
            uncertain.append((cols, "faint mark"))
        elif len(cols) > 1 or outside >= SPLIT_SHARE:
            uncertain.append((cols, "cell boundary"))
        elif top_cut or bottom_cut:
            uncertain.append(([main], "cell boundary"))   # crosses the line into the next row
        else:
            marked.add(main)
    marked -= {k for cols, _ in uncertain for k in cols if len(cols) == 1}
    return sorted(marked), uncertain


# ---------------------------------------------------------------------------
# 4. Fields of one row
# ---------------------------------------------------------------------------
def _clean_date_text(text):
    """The date as written, without an X mark of the first column that the reader glued on."""
    return re.sub(r"(?<=\d)\s*[xX×]+$", "", text.strip())


def iso_date(written, score, crop, reader, today):
    """'YYYY-MM-DD' only when the day, month and year are all clearly readable: an exact date (or a month
    name), confident first reader, and an independent second reader reading the same date. Else None."""
    t = bs._tidy(written)
    md = bs.month_date(t)
    if md is None and not bs.EXACT_DATE.fullmatch(t):
        return None, "date not complete or not clearly readable"
    d, how = bs.parse_date(md or t, today)
    if d is None or how != "exact":
        return None, "date not clearly readable"
    if d > today:
        return None, "date in the future"
    if score < bs.LOW_CONF:
        return None, f"reader unsure about the date ({score:.2f})"
    if reader is None:
        return None, "date not checked by a second reader"
    try:
        second, _ = reader.read(crop)
    except Exception as exc:              # never pretend a date was checked
        return None, f"second reading not possible ({exc})"
    status, _ = bs.compare(d, second, today)
    if status != "agreement":
        return None, f"a second reader reads '{second}'"
    return d.isoformat(), None


def name_fields(lines):
    """Vaccine name, manufacturer, lot number from the text lines of the name cell (top to bottom).
    Returns (name, manufacturer, lot, [notes])."""
    name = maker = lot = None
    notes = []
    for p in lines:
        text = p["text"].strip()
        unsure = p["score"] < bs.LOW_CONF
        unreadable = p["score"] < bs.MIN_SCORE
        prefix = LOT_WORDS.match(text)
        rest = text[prefix.end():].strip() if prefix else None
        compact = re.sub(r"\s", "", text)
        if prefix or (name is not None and LOT_CODE.fullmatch(compact)):
            value = rest if prefix else compact
            if lot is None and value and LOT_CODE.fullmatch(re.sub(r"\s", "", value)):
                lot = None if unreadable else re.sub(r"\s", "", value)
                if unreadable or unsure:
                    notes.append(f"lot number read with low confidence ('{text}')")
            continue
        if any(m in text.lower() for m in MANUFACTURERS):
            if maker is None:
                maker = None if unreadable else text
                if unreadable or unsure:
                    notes.append(f"manufacturer read with low confidence ('{text}')")
            continue
        if name is None:
            name = None if unreadable else text
            if unreadable or unsure:
                notes.append(f"vaccine name read with low confidence ('{text}')")
    return name, maker, lot, notes


# ---------------------------------------------------------------------------
# 5. One photo
# ---------------------------------------------------------------------------
def scan_record(path, today=None, second_reader="default"):
    """Vaccination-record scan of one certificate page. Returns {"vaccination_record_scan": {...}}.
    second_reader: "default" = the scanner's second reader, None = no second reading (then no ISO dates)."""
    today = today or date.today()
    original = bs.load_image(path)                        # a working copy; the file is not touched
    rgb = np.asarray(original)
    warnings = []
    quality, _ = bs.check_image(original)
    warnings += quality

    quad, why = find_corners(rgb)
    if quad is None:
        return _result(warnings=warnings + [why])
    page = rectify(rgb, quad)
    pieces = bs.run_ocr(page)
    page, pieces, turned = bs.fix_orientation(page, pieces)
    if turned:
        warnings.append(f"The page was turned by {turned} degrees before reading.")
    if len(pieces) < bs.FEW_TEXT:
        return _result(rectified=True, warnings=warnings + ["Almost no text was found on the page."])

    kind = cr.page_type(pieces)
    template = TEMPLATES.get(kind, "unknown")
    date_hdr, _ = cr.headers(pieces)
    if template == "unknown" or date_hdr is None:
        return _result(template, True, warnings=warnings + [
            "The vaccination table of the official certificate (Basisimpfungen / Andere Impfungen) was not "
            "found on this page. Nothing was read."])

    gray = np.asarray(page.convert("L"))
    ink = cr.ink_map(page)
    h_text = date_hdr["y2"] - date_hdr["y1"]
    date_pieces = [p for p in pieces if bs.date_like(p["text"]) and p["y1"] > date_hdr["y2"]
                   and abs(bs.cx(p) - bs.cx(date_hdr)) < 0.1 * page.width]
    y_band = max([p["y2"] for p in date_pieces] + [date_hdr["y2"] + 0.3 * page.height])
    grid = cr.find_columns(gray, date_hdr, date_pieces, date_hdr["y2"] + 10, y_band)
    if grid is None:
        return _result(template, True, warnings=warnings + [
            "The component columns of the table could not be found. Nothing was read."])
    grid = refine_grid(gray, grid, date_hdr["y2"] + 10, y_band)
    first, width, tilt, y_mid = grid
    bottom = table_bottom(gray, grid, date_hdr["y2"] + 5, page.height)
    lines, xs = cr.row_lines(ink, grid, date_hdr["y1"], bottom + 0.5 * width)
    lines = [l for l in lines if l > bs.cy(date_hdr)]
    if len(lines) < 2:
        return _result(template, True, warnings=warnings + [
            "The rows of the table could not be found. Nothing was read."])
    table_top = lines[0]

    # headings: from the page, left to right
    title = [p for p in pieces if p["y2"] < table_top and any(
        w.replace(" ", "") in re.sub(r"\s", "", p["text"].lower()) for w in cr.BASIS_WORDS + cr.OTHER_WORDS)]
    y_from = max(p["y2"] for p in title) + 2 if title else table_top - 0.25 * page.height
    headings = read_headings(page, grid, table_top, y_from, date_hdr["x2"])
    labels = []
    for k in range(cr.N_COLUMNS):
        if k in headings:
            text, score = headings[k]
            labels.append(text)
            if score < bs.LOW_CONF:
                warnings.append(f"The heading of column {k + 1} was read as '{text}' with low confidence. "
                                "Please check it.")
        else:
            labels.append(None)                       # blank or unreadable: no name is invented
    unsure_heading = {k for k in headings if headings[k][1] < bs.LOW_CONF}

    def label(k):
        return labels[k] if labels[k] else f"column {k + 1} (no heading read)"

    date_left = date_column_left(ink, date_hdr, table_top, bottom, width)
    reader = None
    if second_reader == "default":
        try:
            reader = bs.make_second_reader()
        except Exception as exc:
            warnings.append(f"The second reader is not available ({exc}); no date was normalised.")
    else:
        reader = second_reader

    rows = []
    for number, (top, low) in enumerate(zip(lines, lines[1:]), start=1):
        if low - top < 0.6 * h_text or low > bottom + 0.5 * width:
            continue
        # row lines are measured at the strip xs; move each text's height along their slant (as row_band does)
        cells = [p for p in pieces if top <= bs.cy(p) - tilt * (xs - bs.cx(p)) < low]
        names = sorted([p for p in cells if bs.cx(p) < date_left], key=lambda p: (p["y1"], p["x1"]))
        dates = sorted([p for p in cells if date_left <= bs.cx(p) < first + 0.3 * width], key=lambda p: p["y1"])
        blank, deep = [], []
        for p in dates:                                   # written dates are not marks
            text = p["text"].strip()
            x2 = p["x2"]
            glued = re.search(r"[xX×]+$", text)
            if glued and len(text) > len(glued.group(0)):
                x2 = p["x1"] + (p["x2"] - p["x1"]) * (len(text) - len(glued.group(0))) / len(text)
            # a date only reaches a little into the first column; an X there stays visible
            blank.append((p["x1"], p["y1"], min(x2, first + 0.15 * width), p["y2"]))
            if x2 > first + 0.5 * width:
                deep.append(p)
        marked, uncertain = row_marks(ink, grid, (top, low), h_text * 1.3, blank)
        if deep and 0 not in marked and not any(0 in cols for cols, _ in uncertain):
            uncertain.append(([0], "cell boundary"))         # the written date runs into the first column
        if not (names or dates or marked or uncertain):
            continue                                      # an empty row

        notes = []
        name, maker, lot, name_notes = name_fields(names)
        notes += name_notes
        date_original = date_iso = None
        if len(dates) == 1:
            p = dates[0]
            date_original = _clean_date_text(p["text"])
            if p["score"] < bs.MIN_SCORE:
                notes.append(f"date not readable ('{p['text']}')")
                date_original = None
            else:
                crop = bs.date_crops(page, [p["x1"], p["y1"], p["x2"], p["y2"]])[0]
                date_iso, why = iso_date(date_original, p["score"], crop, reader, today)
                if why:
                    notes.append(f"date '{date_original}' not normalised: {why}")
        elif len(dates) > 1:
            date_original = "; ".join(_clean_date_text(p["text"]) for p in dates)
            notes.append(f"{len(dates)} dates in one row ({date_original}); not normalised")
        if name is None and not name_notes:
            notes.append("no vaccine name read")
        if date_original is None:
            notes.append("no date read")
        if not marked and not uncertain:
            notes.append("no X mark found")
        if any(k in unsure_heading or labels[k] is None for k in marked):
            notes.append("a marked column has an unclear or no heading")
        cells_out = []
        for cols, reason in uncertain:
            entry = {"possible_components": [label(k) for k in cols], "reason": reason}
            if entry not in cells_out:
                cells_out.append(entry)
        review = bool(cells_out or notes)
        rows.append({"row": number, "vaccine_name": name, "manufacturer": maker, "lot_number": lot,
                     "date_original": date_original, "date_iso": date_iso,
                     "components_marked": [label(k) for k in marked], "uncertain_cells": cells_out,
                     "review_required": review})
        warnings += [f"Row {number}: {n}." for n in notes]
    if not rows:
        warnings.append("No filled rows were found in the table. This does not mean the record is empty: "
                        "please check the page by hand.")
    return _result(template, True, rows, warnings)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    print(json.dumps(scan_record(sys.argv[1]), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
