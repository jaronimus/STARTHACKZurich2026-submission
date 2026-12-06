"""
certificate_reader.py - reader for the official Swiss vaccination certificate (BAG form 311.230),
the layout with one row per vaccine:  vaccine name | date(s) | X marks per disease | stamp.

  python certificate_reader.py photo.jpg          -> readable result
  python certificate_reader.py photo.jpg --json   -> data

For every row it gives:
  vaccine name  -> which vaccine (from the name list)
  date(s)       -> when (each date read by two independent readers, as in booklet_scanner)
  X marks       -> which diseases the vaccination covered ("components")
and compares name and X marks: if they agree, the vaccine is confirmed by two sources;
if they disagree, the pharmacist decides.

Uses booklet_scanner.py (same folder) for reading the text, the dates and the photo check.
"""
import json
import os
import re
import sys
import time
from datetime import date

import numpy as np

import booklet_scanner as bs

# The 11 disease columns of the official form, left to right (the order is printed on the form)
BASIS_COLUMNS = ["diphtheria", "tetanus", "pertussis", "polio", "hib", "hepatitis_b", "pneumococcal",
                 "measles", "mumps", "rubella", "hpv"]
OTHER_COLUMNS = ["hepatitis_a", "meningococcal", "tbe", "varicella", "tuberculosis", "zoster",
                 "free_1", "free_2", "free_3", "free_4", "free_5"]     # free columns: often "Grippe", "Covid"
N_COLUMNS = 11
BASIS_WORDS = ("basisimpfungen", "vaccinations de base", "vaccinazioni di base")
OTHER_WORDS = ("andere impfungen", "autres vaccinations", "altre vaccinazioni")
STAMP_HEADERS = ("stempel", "timbre", "timbro")

MARK_MIN = float(os.environ.get("MARK_MIN", "0.02"))   # share of dark pixels for "this cell has an X"


# ---------------------------------------------------------------------------
# 1. Page type and table header
# ---------------------------------------------------------------------------
def page_type(pieces):
    text = " ".join(p["text"].lower() for p in pieces)
    compact = re.sub(r"\s+", "", text)
    if any(w.replace(" ", "") in compact for w in BASIS_WORDS):
        return "basis"
    if any(w.replace(" ", "") in compact for w in OTHER_WORDS):
        return "other"
    return None


def headers(pieces):
    date_hdr = next((p for p in pieces if p["text"].strip().lower() in bs.DATE_HEADERS), None)
    stamp_hdr = next((p for p in pieces if p["text"].strip().lower().startswith(STAMP_HEADERS)), None)
    return date_hdr, stamp_hdr


# ---------------------------------------------------------------------------
# 2. The disease columns: find the thin vertical lines, correcting a slight tilt of the photo
# ---------------------------------------------------------------------------
def find_columns(gray, date_hdr, date_pieces, y_top, y_bottom):
    """Returns (left border of column 1, column width, tilt) or None.
    tilt = how many pixels the columns shift to the right per pixel downwards."""
    band = gray[int(y_top):int(y_bottom)].astype(np.int16)
    if band.shape[0] < 20:
        return None
    edges = (np.abs(np.diff(band, axis=1)) > 25).astype(np.float32)
    h, w = edges.shape
    ys = np.arange(h)
    best = None
    for tilt in np.arange(-0.10, 0.1001, 0.01):            # try small tilts, keep the sharpest lines
        shift = np.round(tilt * (ys - h / 2)).astype(int)
        prof = np.zeros(w + 200, dtype=np.float32)
        for y in range(0, h, 2):                              # every second row is enough
            s = shift[y]
            prof[100 - s:100 - s + w] += edges[y]
        prof = prof[100:100 + w] / (h / 2)
        score = np.sort(prof)[-12:].mean()                    # the 12 strongest lines
        if best is None or score > best[0]:
            best = (score, tilt, prof)
    _, tilt, prof = best

    x_from = int(np.median([p["x2"] for p in date_pieces])) - 4 if date_pieces else int(date_hdr["x2"])
    seg = prof[x_from:x_from + 400]
    peaks = [x_from + i for i in range(1, len(seg) - 1)
             if seg[i] >= 0.3 and seg[i] >= seg[i - 1] and seg[i] >= seg[i + 1]]
    lines = []
    for x in peaks:
        if not lines or x - lines[-1] >= 6:
            lines.append(x)
    if len(lines) < 4:
        return None
    gaps = np.diff(lines)
    width = float(np.median([g for g in gaps if g < 1.6 * np.median(gaps)]))
    # fit a regular grid through the detected lines (some lines may be missing)
    phase = np.median([(x - lines[0]) % width for x in lines])
    first = lines[0] + phase if phase < width / 2 else lines[0] - (width - phase)
    while first - width >= x_from:                            # the first column starts at the date column
        first -= width
    return first, width, tilt, (y_top + y_bottom) / 2


INK_MIN = 45          # how much darker than the paper around it a pixel must be to count as ink


def ink_map(img):
    """How much darker each pixel is than the paper around it (0 = paper). Works for blue and black pens
    and for the grey shaded columns: the darkest colour channel is compared with its local median."""
    import cv2
    rgb = np.asarray(img.convert("RGB"))
    low = rgb.min(axis=2)                                     # blue ink is dark in the red channel
    paper = cv2.medianBlur(low, 21)
    return np.clip(paper.astype(np.int16) - low.astype(np.int16), 0, 255).astype(np.uint8)


def row_lines(ink, grid, y_top, y_bottom):
    """The printed horizontal lines between the rows, measured in a strip in the middle of the columns.
    Returns their heights (at the strip) and the strip's x position."""
    import cv2
    first, width, tilt, y_mid = grid
    xs = first + 5.5 * width
    x_a, x_b = int(xs - 1.5 * width), int(xs + 1.5 * width)
    y_top, y_bottom = int(max(0, y_top)), int(min(ink.shape[0], y_bottom))
    strip = ink[y_top:y_bottom, x_a:x_b]
    # straighten the strip: a row line drops by tilt pixels per pixel to the left
    shear = np.zeros_like(strip)
    for j in range(strip.shape[1]):
        shear[:, j] = np.roll(strip[:, j], int(round(tilt * (x_a + j - xs))))
    flat = (shear > 18).astype(np.uint8)
    prof = flat.mean(axis=1)
    lines, run = [], []
    for y, v in enumerate(prof):
        if v > 0.5:
            run.append(y)
        elif run:
            lines.append(y_top + sum(run) / len(run)); run = []
    if run:
        lines.append(y_top + sum(run) / len(run))
    merged = []                                                # a thick or double line counts once
    for l in lines:
        if merged and l - merged[-1] < 0.5 * width:
            merged[-1] = (merged[-1] + l) / 2
        else:
            merged.append(l)
    return merged, xs


def row_band(lines, xs, tilt, x_date, y_date, fallback):
    """The two row lines around a date (heights at the strip). The date sits left of the grid, so its
    height is moved along the slant of the row lines (rows lean the opposite way to the columns)."""
    y = y_date - tilt * (xs - x_date)
    above = [l for l in lines if l < y]
    below = [l for l in lines if l > y]
    gaps = [b - a for a, b in zip(lines, lines[1:]) if b - a > fallback]
    step = float(np.median(gaps)) if gaps else None
    if above and not below and step and y - above[-1] < step:
        below = [above[-1] + step]                # last row: the closing line was not found
    if below and not above and step and below[0] - y < step:
        above = [below[0] - step]
    if not above or not below or below[0] - above[-1] > 3 * fallback:
        return None
    return above[-1], below[0]


def text_boxes(pieces):
    """Boxes of the written dates, so their digits are not taken for X marks when the date runs into the
    first column. When the reader glued X marks to the date ('02.JUNI1996XXXX'), only the date part is kept."""
    import re
    boxes = []
    for p in pieces:
        t = p["text"].strip()
        if not bs.date_like(t):
            continue
        glued = re.search(r"[xX×]{2,}\s*$", t) is not None     # X marks read as part of the date
        boxes.append((p["x1"], p["y1"], p["x2"], p["y2"], glued))
    return boxes


def marks_in_row(ink, grid, band, xs, mark_height, blank=()):
    """Find the handwritten marks (X, x) between two row lines as separate blobs of ink and give each the
    column its centre falls in. Printed table lines (long and thin) are not marks.
    Returns (sorted list of column indices, list of blobs for checking)."""
    import cv2
    first, width, tilt, y_mid = grid
    top, bottom = band
    reach = abs(tilt) * 6 * width                             # how far the row lines lean across the grid
    y1, y2 = int(max(0, top - reach)), int(min(ink.shape[0], bottom + reach))
    x_a = int(max(0, first - 0.3 * width + min(tilt * (y1 - y_mid), tilt * (y2 - y_mid))))
    x_b = int(min(ink.shape[1], first + (N_COLUMNS + 0.3) * width + max(tilt * (y1 - y_mid), tilt * (y2 - y_mid))))
    if y2 - y1 < 5 or x_b - x_a < width:
        return [], []
    dark = (ink[y1:y2, x_a:x_b] > INK_MIN).astype(np.uint8)
    for bx1, by1, bx2, by2, glued in blank:                   # written dates are not marks
        if glued:
            bx2 = min(bx2, first)                                 # keep the X marks glued to the date
        dark[max(0, int(by1) - y1):max(0, int(by2) - y1 + 1), max(0, int(bx1) - x_a):max(0, int(bx2) - x_a + 1)] = 0
    # remove printed lines: long horizontal or vertical runs of dark pixels
    horiz = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (int(width * 1.5), 1)))
    vert = cv2.morphologyEx(dark, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(8, int((bottom - top) * 0.6)))))
    marks = dark & ~(horiz | vert).astype(bool)
    n, _, stats, cents = cv2.connectedComponentsWithStats(marks.astype(np.uint8), connectivity=8)
    inset = 0.1 * (bottom - top)
    found, blobs = set(), []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 15 or h < max(5, 0.2 * mark_height) or h > 2.5 * mark_height:
            continue                                     # dust, or something too tall to be a tick
        if w < max(4, 0.2 * mark_height) or h > 4 * w:
            continue                                     # a thin leftover of a vertical printed line
        if w >= 0.9 * width and area < 0.2 * w * h:
            continue                                     # a thin leftover of a row line (flat and hollow)
        cx_, cy_ = cents[i][0] + x_a, cents[i][1] + y1
        y_row = cy_ + tilt * (cx_ - xs)                  # its height measured at the strip, like the lines
        if not (top + inset < y_row < bottom - inset):
            continue                                     # belongs to the row above or below
        shift = tilt * (cy_ - y_mid)
        # one blob can be several X marks that touch each other: give it every column it covers
        left, right = x + x_a - first - shift, x + w + x_a - first - shift
        cols = range(int(max(0, left) // width), int(min(N_COLUMNS * width - 1, right - 1) // width) + 1) \
            if w > 1.2 * width else [int((cx_ - first - shift) // width)]
        for k in cols:
            if 0 <= k < N_COLUMNS:
                found.add(k)
                blobs.append((k, int(cx_), int(cy_), int(w), int(h), int(area)))
    return sorted(found), blobs


# Which X marks each vaccine name should have: (must have, may also have). Short names for the columns.
_C = {"D": "diphtheria", "T": "tetanus", "P": "pertussis", "Po": "polio", "Hib": "hib", "HepB": "hepatitis_b",
      "Pneu": "pneumococcal", "M": "measles", "Mu": "mumps", "R": "rubella", "HPV": "hpv", "HepA": "hepatitis_a",
      "Men": "meningococcal", "TBE": "tbe", "V": "varicella", "TB": "tuberculosis", "Z": "zoster"}
FREE = {"free_1", "free_2", "free_3", "free_4", "free_5"}


def expected_marks(name, name_text, group=None):
    """From the vaccine name, which disease columns should have an X: (must, may) as sets of column names,
    or None if the name does not tell (then only the vaccine type is compared). Looks at the text as written,
    because e.g. 'Infanrix hexa' (6 diseases) and 'Infanrix DTPa-IPV' (4) are both matched as 'infanrix'."""
    t = (name_text or "").lower().replace(" ", "")
    def S(*k): return {_C[x] for x in k}
    if name in ("infanrix", "dtpa", "hexyon", "vaxelis"):
        if "hexa" in t or "hexe" in t or "hepb" in t or name in ("hexyon", "vaxelis"):
            return S("D", "T", "P", "Po", "Hib", "HepB"), set()
        if "ipv" in t or "ipu" in t or "polio" in t:
            return S("D", "T", "P", "Po"), S("Hib")
        return S("D", "T", "P"), S("Po", "Hib", "HepB")
    if name == "boostrix":
        return S("D", "T", "P"), S("Po")
    if name in ("td", "td-pur"):
        return S("D", "T"), set()
    if name == "revaxis":
        return S("D", "T", "Po"), set()
    table = {
        "pneumococcal": (S("Pneu"), set()), "tbe": (S("TBE"), set()), "zoster": (S("Z"), set()),
        "proquad": (S("M", "Mu", "R", "V"), set()), "mmrv": (S("M", "Mu", "R", "V"), set()),
        "rorv": (S("M", "Mu", "R", "V"), set()), "priorix-tetra": (S("M", "Mu", "R", "V"), set()),
        "mmr": (S("M", "Mu", "R"), set()), "ror": (S("M", "Mu", "R"), set()),
        "havrix": (S("HepA"), set()), "twinrix": (S("HepA", "HepB"), set()), "engerix": (S("HepB"), set()),
        "bexsero": (S("Men"), set()), "menveo": (S("Men"), set()), "nimenrix": (S("Men"), set()),
        "gardasil": (S("HPV"), set()), "varivax": (S("V"), set()), "varilrix": (S("V"), set()),
    }
    if group in ("pneumococcal", "tbe", "zoster"):
        return table[group]
    if name == "priorix":
        return table["priorix-tetra"] if "tetra" in t else table["mmr"]
    if name in table:
        return table[name]
    return None


def group_from_components(components):
    c = set(components)
    if c & {"diphtheria", "tetanus"}:
        return "dt"
    for g in ("pneumococcal", "tbe", "zoster"):
        if g in c:
            return g
    named = c - {"free_1", "free_2", "free_3", "free_4", "free_5"}
    return "other" if named else None          # only a free column: the X marks can't tell the vaccine


# ---------------------------------------------------------------------------
# 3. Read one certificate page
# ---------------------------------------------------------------------------
def read_certificate(path, today=None, verify_mode=None, prepared=None):
    """Read one certificate page. Gives the same result format as booklet_scanner.read_booklet, plus
    'components' (the diseases with an X) and 'vaccine_check' (does the name match the X marks) per entry."""
    today = today or date.today()
    mode = verify_mode or bs.VERIFY
    prepared = prepared or bs.prepare(path)
    t0 = time.perf_counter() - prepared["t_check"] - prepared["t_ocr"]
    img, pieces = prepared["img"], [dict(p) for p in prepared["pieces"]]
    warnings, measures, turned = list(prepared["warnings"]), prepared["measures"], prepared["turned"]
    steps = {"ocr": prepared["t_check"] + prepared["t_ocr"]}
    t = time.perf_counter()
    width, height = img.width, img.height
    warnings += bs.check_layout(pieces, width, height)
    entries, ignored, pages, dob = bs.analyse(pieces, width, height, today)
    steps["rows"] = time.perf_counter() - t; t = time.perf_counter()
    bs.verify(entries, img, today, mode, None, dob)
    steps["second_reader"] = time.perf_counter() - t; t = time.perf_counter()
    warnings += bs.hidden_dates(pieces, entries, height)

    # --- X marks
    kind = page_type(pieces)
    columns = BASIS_COLUMNS if kind == "basis" else OTHER_COLUMNS if kind == "other" else None
    date_hdr, _ = headers(pieces)
    gray = np.asarray(img.convert("L"))
    grid, lines, xs = None, [], 0
    if columns and date_hdr and entries:
        date_pieces = [p for p in pieces if bs.date_like(p["text"]) and abs(bs.cx(p) - bs.cx(date_hdr)) < 0.1 * width
                       and p["y1"] > date_hdr["y2"]]
        y_bottom = max(e["box"][3] for e in entries)
        grid = find_columns(gray, date_hdr, date_pieces, date_hdr["y2"] + 10, y_bottom)
        if grid:
            ink = ink_map(img)
            dates_written = text_boxes(pieces)
            lines, xs = row_lines(ink, grid, date_hdr["y1"], y_bottom + 3 * (date_hdr["y2"] - date_hdr["y1"]))
    if columns is None:
        warnings.append("This page is not recognised as an official certificate page (Basisimpfungen / "
                        "Andere Impfungen). X marks were not read.")
    elif grid is None and entries:
        warnings.append("The disease columns could not be found. X marks were not read; the vaccine comes "
                        "from the name only.")

    for e in entries:
        e["components"], e["vaccine_check"] = [], "name_only"
        if not grid:
            continue
        dy1, dy2 = e["date_box"][1], e["date_box"][3]
        band = row_band(lines, xs, grid[2], (e["date_box"][0] + e["date_box"][2]) / 2, (dy1 + dy2) / 2, dy2 - dy1)
        if band is None:
            e["vaccine_check"] = "name_only (row lines not found)"
            continue
        marked, _ = marks_in_row(ink, grid, band, xs, dy2 - dy1, dates_written)
        e["components"] = [columns[k] for k in marked]
        by_marks = group_from_components(e["components"])
        by_name = e["group"]
        if by_marks is None:
            e["vaccine_check"] = "name_only" if e["components"] == [] else "name_only (free column)"
        elif by_name is None:
            e["group"], e["vaccine_check"] = by_marks, "marks_only"
            e["flags"].append("vaccine name not readable, vaccine taken from the X marks - please confirm")
            if e["problem"] == bs.NO_NAME:
                e["problem"] = None
                bs._recheck(e, today, dob)
        elif by_name == by_marks:
            exp = expected_marks(e.get("name"), e.get("name_text"), by_name)
            got = set(e["components"]) - FREE
            if exp is None:
                e["vaccine_check"] = "agreement (type only)"     # name not in the list: only the type compared
            else:
                must, may = exp[0] & set(columns), exp[1] & set(columns)
                if must <= got <= must | may:
                    e["vaccine_check"] = "agreement"
                else:
                    e["vaccine_check"] = "marks differ"
                    missing, extra = sorted(must - got), sorted(got - must - may)
                    if e["problem"] is None:
                        e["problem"] = ("the X marks do not fully match the vaccine name"
                                        + (f"; missing X: {', '.join(missing)}" if missing else "")
                                        + (f"; extra X: {', '.join(extra)}" if extra else "")
                                        + ". Please check the row")
        else:
            e["vaccine_check"] = "disagreement"
            if e["problem"] is None:
                e["problem"] = (f"vaccine name says '{by_name}', X marks say '{by_marks}' "
                                f"({', '.join(e['components'])}). Please check")
    bs.mark_duplicates(entries)
    steps["x_marks"] = time.perf_counter() - t

    history, unclear = [], []
    for e in entries:
        status = e["verification_status"]
        if status == "not_checked" and e["how"] in ("invalid",):
            status = "invalid"
        item = {"vaccine": e["group"], "date": e["date"].isoformat() if e["date"] else None,
                "page": e["page"], "read_as": e["date_text"], "name_read": e["name_text"], "name": e["name"],
                "notes": e["flags"], "box": [round(v) for v in e["box"]],
                "ocr_primary": e["date_text"], "ocr_secondary": e["ocr_secondary"],
                "verification_status": status, "check_reasons": e["check_reasons"],
                "would_select": e.get("would_select", []), "second_seconds": e["second_seconds"],
                "suggestions": e["suggestions"],
                "components": e["components"], "vaccine_check": e["vaccine_check"]}
        if e["problem"] is None:
            item["needs_confirmation"] = bool(e["flags"])
            item["requires_manual_review"] = (bool(e["flags"]) or status in ("manual_review", "disagreement", "unreadable")
                                              or e["vaccine_check"] != "agreement")
            history.append(item)
        else:
            item["reason"] = e["problem"]
            item["requires_manual_review"] = True
            unclear.append(item)
    if not entries:
        warnings.append("No vaccination entries could be read from this photo. This does NOT mean there are "
                        "none: please retake the photo or check the booklet by hand.")
    quality = {"ok": not warnings, "warnings": warnings, "turned_by_degrees": turned, "measures": measures}
    return {"layout": "certificate", "page_type": kind, "columns_found": bool(grid),
            "photo_quality": quality, "history": history, "unclear": unclear, "ignored": ignored, "pages": pages,
            "date_of_birth": dob.isoformat() if dob else None, "verify_mode": mode,
            "dates_checked_twice": sum(1 for e in entries if e["ocr_secondary"] is not None),
            "seconds": round(time.perf_counter() - t0, 2),
            "seconds_detail": {k: round(v, 2) for k, v in steps.items()}}


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    res = read_certificate(sys.argv[1])
    if "--json" in sys.argv:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    print(f"\n{sys.argv[1]}: page type '{res['page_type']}', columns found: {res['columns_found']}, "
          f"{res['seconds']:.1f} s")
    print("  time per step: " + ", ".join(f"{k} {v:.2f} s" for k, v in res["seconds_detail"].items()))
    for w in res["photo_quality"]["warnings"]:
        print(f"  ! PHOTO: {w}")
    print("\nOK (pharmacist still glances over them):")
    for h in res["history"]:
        print(f"  {h['date']}  {h['vaccine'] or '-':<13} name '{h['name_read'] or '-'}'  "
              f"X: {', '.join(h['components']) or '-'}  [{h['vaccine_check']}]"
              + ("  (please confirm)" if h["requires_manual_review"] else ""))
        for note in h["notes"]:
            print(f"        ! {note}")
    print("\n?? Unclear (the pharmacist decides):")
    for u in res["unclear"]:
        print(f"  '{u['read_as']}'  {u['vaccine'] or '-':<13} name '{u['name_read'] or '-'}'  "
              f"X: {', '.join(u['components']) or '-'}  -> {u['reason']}")
        for s in u["suggestions"]:
            print(f"        suggestion: {s['date']} (from {s['from']})")


if __name__ == "__main__":
    main()
