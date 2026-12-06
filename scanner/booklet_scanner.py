"""
booklet_scanner.py - reads a photo of a paper vaccination booklet. Everything in one file, fully local.

  python booklet_scanner.py photo.jpg            -> readable result
  python booklet_scanner.py photo.jpg --json     -> data for the team
  python booklet_scanner.py photo.jpg --boxes    -> also saves photo_boxes.jpg
  python booklet_scanner.py photo.jpg --verify=off|selective|all   (second reader, default: all)

From Python:
  from booklet_scanner import read_booklet
  result = read_booklet("photo.jpg")
  # result["photo_quality"]  warnings about the photo (blurry, dark, cut off, rotated, hidden dates)
  # result["history"]        accepted entries (pharmacist still glances over them)
  # result["unclear"]        entries the pharmacist must check, with one-click "suggestions"
  # result["ignored"]        dates that are not vaccinations (e.g. date of birth)

How it works:
  0. Photo check: blurry? dark? upside down or sideways (turned automatically)? cut off?
  1. First reader: RapidOCR (PP-OCRv3) reads all text on the photo.
  2. Rules: find dates and vaccine names, check them (real date, not in the future, after birth, order).
  3. Second reader: PaddleOCR PP-OCRv6 re-reads suspicious dates independently (fallback: GLM-OCR).
  4. Compare: agreement -> accepted; disagreement -> pharmacist, with both readings as suggestions.
  Nothing is ever corrected automatically. Vaccination rules (what is due) are NOT part of this file.

Needs: python -m pip install rapidocr_onnxruntime      and the 'models' folder next to this file.
"""
import base64
import difflib
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date

import numpy as np
from PIL import Image, ImageDraw, ImageOps

MAX_EDGE = int(os.environ.get("MAX_EDGE", "1600"))
MIN_SCORE = float(os.environ.get("MIN_SCORE", "0.6"))   # OCR confidence below this -> unclear

# ---------------------------------------------------------------------------
# Vaccine names (VERIFY against the official documents). Written in lower case.
# ---------------------------------------------------------------------------
NAMES = {
    "tbe": ["fsme", "tbe", "encepur", "fsme-immun", "fsme immun", "fsmeimmun", "zecken", "tiques"],
    "dt": ["tetanus", "tetanos", "tétanos", "diphtherie", "diphterie", "diphtérie", "dt", "td", "td-pur",
           "dtpa", "dtap", "tdap", "dtp", "dtpa-ipv", "dt-ipv", "boostrix", "revaxis", "adacel", "infanrix",
           "dite", "di te", "ditepe", "ditepen", "diteper", "bitepe", "bitepen", "biteper", "tepen", "teper"],
    "influenza": ["grippe", "influenza", "flu", "fluarix", "influvac", "vaxigrip", "efluelda", "fluad"],
    "covid19": ["covid", "covid-19", "comirnaty", "spikevax", "nuvaxovid"],
    "zoster": ["zoster", "shingrix", "zona", "gurtelrose", "gürtelrose"],
    "pneumococcal": ["pneumo", "pneumokokken", "pneumocoques", "prevenar", "pneumovax", "vaxneuvance", "ppv23", "pcv"],
    "other": ["mmr", "ror", "priorix", "masern", "rougeole", "hepatitis", "hépatite", "hepatite", "engerix",
              "twinrix", "havrix", "hpv", "gardasil", "menveo", "mencevax", "bexsero", "nimenrix",
              "meningokokken", "méningocoques", "dukoral", "varivax", "stamaril", "polio", "ipv",
              "proquad", "priorix-tetra", "mmrv", "rorv", "havrix", "meningokokken b"],
}
# Parts of combination vaccines: alone they don't decide the vaccine on a page with a core heading
WEAK = {"polio", "ipv"}
# Problem of a well read date without a vaccine name. The vaccine is then left empty, never guessed
NO_NAME = "no vaccine name found for this date"
CORE = ["tbe", "dt", "influenza", "covid19", "zoster", "pneumococcal"]
NOTE_WORDS = ["next", "nächste", "naechste", "nachste", "prochaine", "rappel le", "fällig", "geplant",
              "nächster impftermin", "nachster impftermin", "prossima vaccinazione"]
# Column headers of the vaccination table (exact cell text), used to understand the layout
DATE_HEADERS = {"datum", "date", "data", "datum:"}
VACCINE_HEADERS = ("impfstoff", "vaccin", "vaccino")
# Titles of the vaccination tables of the official certificate (spaces ignored: OCR often drops them)
TABLE_TITLES = ("basisimpfungen", "vaccinationsdebase", "vaccinazionidibase",
                "andereimpfungen", "autresvaccinations", "altrevaccinazioni")
# Month names on stamps and handwriting ("02. JUNI 1996", "12. MRZ. 2024", "7.Mai76", "22 avr. 2021")
MONTHS = {"jan": 1, "jän": 1, "janv": 1, "januar": 1, "janvier": 1, "gen": 1, "feb": 2, "febr": 2, "fév": 2,
          "fev": 2, "févr": 2, "fevr": 2, "februar": 2, "février": 2, "mär": 3, "mar": 3, "mrz": 3, "märz": 3,
          "marz": 3, "mars": 3, "apr": 4, "april": 4, "avr": 4, "avril": 4, "mai": 5, "may": 5, "mag": 5,
          "jun": 6, "juni": 6, "juin": 6, "giu": 6, "jul": 7, "juli": 7, "juil": 7, "juillet": 7, "lug": 7,
          "aug": 8, "august": 8, "août": 8, "aout": 8, "ago": 8, "sep": 9, "sept": 9, "set": 9, "okt": 10,
          "oct": 10, "ott": 10, "nov": 11, "dez": 12, "dec": 12, "déc": 12, "dic": 12}
PERSONAL_WORDS = ["geburtsdatum", "naissance", "nascita", "personliche", "persönliche", "personnelles",
                  "vorname", "prenom", "prénom"]
NOT_A_DATE_WORDS = ("exp", "lot", "ch.b", "mhd", "verw")

# Second reader (section 6). VERIFY = off | selective | all
VERIFY = os.environ.get("VERIFY", "all")   # all = every date is read twice (about 0.01-0.02 s per date)
LOW_CONF = float(os.environ.get("LOW_CONF", "0.80"))          # below this the date gets a second reading
# (0.80 selected both misread dates in the 12 test photos; tuned on those photos, re-check with new booklets)
CHECK_LATEST = os.environ.get("CHECK_LATEST", "1") == "1"      # always re-read the latest dose per vaccine
SECOND_BUDGET = float(os.environ.get("SECOND_BUDGET", "20"))   # max seconds for second readings per photo
BIRTH_WORDS = ("geburtsdatum", "naissance", "nascita", "date of birth")

# Rule placeholder: TBE = 3 doses, booster every 10 years (VERIFY against BAG plan + add source)
TBE_DOSES, TBE_YEARS = 3, 10

# Letters the OCR often reads instead of digits, only applied inside date-like pieces
CONFUSABLE = str.maketrans({"O": "0", "o": "0", "D": "0", "Q": "0", "S": "5", "s": "5", "l": "1", "I": "1",
                            "i": "1", "|": "1", "!": "1", "q": "9", "g": "9", "B": "8", "Z": "2",
                            "z": "2", ",": "."})
EXACT_DATE = re.compile(r"^(\d{1,2})[./\-](\d{1,2})[./\-](\d{4}|\d{2})$")
EMBEDDED_DATE = re.compile(r"(?<!\d)\d{1,2}[./]\d{1,2}[./](?:\d{4}|\d{2})(?!\d)")


# ---------------------------------------------------------------------------
# 0. Photo check: warns the pharmacist instead of silently returning fewer results
#    (thresholds measured on the 12 test photos and deliberately spoiled copies)
# ---------------------------------------------------------------------------
SHARP_MIN = float(os.environ.get("SHARP_MIN", "60"))    # good photos 209-929, blurry 2-9
DARK_MAX = float(os.environ.get("DARK_MAX", "100"))     # good photos 173-238, dark 61
EDGE_MIN = float(os.environ.get("EDGE_MIN", "4"))       # % gap between text and photo edge; good >= 7.9
FEW_TEXT = 8                                            # fewer text pieces = probably not a booklet page
HEADER_WORDS = ("datum", "date", "impfstoff", "vaccin", "vaccino", "handelsname")


def check_image(img):
    """Before reading: blurry or dark? Returns (warnings, measures). Takes a few hundredths of a second."""
    g = np.asarray(img.convert("L"), dtype=np.float32)
    lap = -4 * g[1:-1, 1:-1] + g[:-2, 1:-1] + g[2:, 1:-1] + g[1:-1, :-2] + g[1:-1, 2:]
    sharp, bright = float(lap.var()), float(g.mean())
    warnings = []
    if bright < DARK_MAX:
        warnings.append("The photo is too dark. Please retake it with more light.")
    elif sharp < SHARP_MIN:
        warnings.append("The photo is blurry. Please hold still and retake it.")
    return warnings, {"sharpness": round(sharp, 1), "brightness": round(bright, 1)}


def _orientation(pieces, height):
    """Which way is the photo turned? 0 = fine, otherwise the angles worth trying."""
    if not pieces:
        return []
    tall = sum((p["y2"] - p["y1"]) > (p["x2"] - p["x1"]) for p in pieces) / len(pieces)
    if tall > 0.5:
        return [90, 270]                                    # sideways: text lines stand upright
    hdr = [cy(p) for p in pieces if p["text"].strip().lower() in DATE_HEADERS]
    if hdr and sorted(hdr)[len(hdr) // 2] / height > 0.5:
        return [180]                                        # table header in the lower half: upside down
    return []


def fix_orientation(img, pieces):
    """Turn the photo if it is upside down or sideways, read it again. Costs one extra OCR only then."""
    for angle in _orientation(pieces, img.height):
        turned = img.rotate(angle, expand=True)
        p2 = run_ocr(turned)
        if p2 and not _orientation(p2, turned.height):
            return turned, p2, angle
    return img, pieces, 0


def check_layout(pieces, width, height):
    """After reading: almost no text? text touching the edge (page cut off)?"""
    if len(pieces) < FEW_TEXT:
        return ["Almost no text was found. Is this a page of the vaccination booklet? Please retake the photo."]
    warnings = []
    gaps = {"top": min(p["y1"] for p in pieces) / height, "bottom": (height - max(p["y2"] for p in pieces)) / height,
            "left": min(p["x1"] for p in pieces) / width, "right": (width - max(p["x2"] for p in pieces)) / width}
    cut = [side for side, gap in gaps.items() if gap * 100 < EDGE_MIN]
    if cut:
        warnings.append(f"The page may be cut off at the {' and '.join(cut)}. "
                        "Please photograph the whole page with some space around it.")
    return warnings


def hidden_dates(pieces, entries, height):
    """A vaccine name in a table row where no date was found: glare, a smudge or a finger may hide the date."""
    orphans = []
    for page in {p.get("page", 1) for p in pieces}:
        mine = [p for p in pieces if p.get("page", 1) == page]
        hdr = [cy(p) for p in mine if any(w in p["text"].lower() for w in HEADER_WORDS)]
        table_top = max(hdr) if hdr else 0.25 * height
        bands = [(e["box"][1], e["box"][3]) for e in entries if e["page"] == page]
        for p in mine:
            if cy(p) <= table_top or not vaccine_matches(p["text"]):
                continue
            if not any(top <= cy(p) < bottom for top, bottom in bands):
                orphans.append(p["text"])
    if orphans:
        return [f"A vaccine name was found without a readable date ({', '.join(orphans[:3])}). "
                "Glare, a shadow or a finger may hide the date. Please check that row or retake the photo."]
    return []


# ---------------------------------------------------------------------------
# 1. Photo and OCR
# ---------------------------------------------------------------------------
def load_image(path):
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    img.thumbnail((MAX_EDGE, MAX_EDGE))
    return img


_ENGINE = None


# onnxruntime's default is one thread per core. On processors with fast and slow cores that made reading
# several times slower (measured: 3 photos 54-79 s, with 3 threads 8-15 s, same result)
OCR_THREADS = int(os.environ.get("OCR_THREADS", "3"))


def run_ocr(img):
    global _ENGINE
    if _ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR
        _ENGINE = RapidOCR(intra_op_num_threads=OCR_THREADS)    # load once, reuse for every photo
    result, _ = _ENGINE(np.array(img)[:, :, ::-1])
    pieces = []
    for box, text, score in result or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        pieces.append({"text": text.strip(), "score": float(score),
                       "x1": min(xs), "x2": max(xs), "y1": min(ys), "y2": max(ys)})
    return pieces


def cy(p):
    return (p["y1"] + p["y2"]) / 2


def cx(p):
    return (p["x1"] + p["x2"]) / 2


# ---------------------------------------------------------------------------
# 2. Vaccine names
# ---------------------------------------------------------------------------
_ALL_NAMES = [(g, n) for g, names in NAMES.items() for n in names]


def vaccine_matches(text):
    """All (group, name) found in a text: exact words, then without hyphens/spaces, then small typos."""
    t = text.lower()
    found = []
    for g, n in _ALL_NAMES:
        if re.search(rf"(^|[^a-zäöüéè]){re.escape(n)}([^a-zäöüéè]|$)", t):
            found.append((g, n))
    if not found:
        compact = re.sub(r"[^a-zäöüéè]", "", t)
        for g, n in _ALL_NAMES:
            nc = re.sub(r"[^a-zäöüéè]", "", n)
            # spaces or hyphens may be missing ("FSMEImmun"), but the name must start a word:
            # "tiques" (ticks) must not be found inside "anaphylactiques"
            spaced = r"[^a-zäöüéè]*".join(re.escape(ch) for ch in nc)
            if len(nc) >= 6 and nc in compact and re.search(rf"(^|[^a-zäöüéè]){spaced}", t):
                found.append((g, n))
    if not found:  # typos like "Twnrix", "Comimaty" (only for longer words, to avoid false hits)
        long_names = {re.sub(r"[^a-zäöüéè]", "", n): (g, n) for g, n in _ALL_NAMES if len(n) >= 6}
        for word in re.findall(r"[a-zäöüéè]{5,}", t):
            for key, gn in long_names.items():
                # compare the whole word and its beginning ("comimatych" -> "comimaty" vs "comirnaty")
                prefixes = [word[:n] for n in range(len(key) - 1, len(key) + 2)]
                if max(difflib.SequenceMatcher(None, w, key).ratio() for w in [word] + prefixes) >= 0.8:
                    found.append(gn)
                    break
    return found


def decide_group(matches, heading_group=None):
    """Core vaccines win over 'other'; weak parts (polio, ipv) alone defer to a core page heading."""
    if not matches:
        return None, None
    core = [m for m in matches if m[0] in CORE]
    if core:
        return core[0]
    strong_other = [m for m in matches if m[1] not in WEAK]
    if not strong_other and heading_group in CORE:
        return heading_group, matches[0][1]
    return matches[0]


# ---------------------------------------------------------------------------
# 3. Dates
# ---------------------------------------------------------------------------
def _year(y, today):
    year = int(y)
    if len(y) == 2:
        year = 2000 + year if 2000 + year <= today.year else 1900 + year
    return year


def month_date(text):
    """'02.JUNI1996', '12. MRZ. 2024', '7.Mai76' -> '02.06.1996' etc., else None."""
    t = re.sub(r"[xX×]{2,}$", "", text.strip())                # X marks of the next columns glued on
    m = re.fullmatch(r"(\d{1,2})\s*[.,]?\s*([A-Za-zÄÖÜäöüéû]{3,9})\s*\.?\s*(\d{4}|\d{2})", t)
    if not m:
        return None
    word = m.group(2).lower()
    month = MONTHS.get(word) or MONTHS.get(word[:4]) or MONTHS.get(word[:3])
    if not month:      # small OCR typos in the month name ("JUUN" -> "juni"); digits are never guessed
        close = difflib.get_close_matches(word, MONTHS.keys(), n=1, cutoff=0.75)
        month = MONTHS[close[0]] if close else None
    if not month:
        return None
    return f"{int(m.group(1)):02d}.{month:02d}.{m.group(3)}"


def date_like(text):
    """Return the cleaned text if a piece looks like a handwritten date, else None."""
    md = month_date(text)
    if md:
        return md
    raw = re.sub(r"[xX×]{2,}$", "", text.strip()).replace(":", ".").replace("：", ".")
    spaced = re.sub(r"(?<=\d)\s+(?=\d)", ".", raw)           # "14.04 15" -> "14.04.15"
    t = spaced if EXACT_DATE.match(spaced.translate(CONFUSABLE)) else raw.replace(" ", "")
    if any(w in t.lower() for w in NOT_A_DATE_WORDS):
        return None
    digits = sum(c.isdigit() for c in t)
    has_sep = bool(re.search(r"[.,/\-]", t))
    if len(t) > 12 or digits < 3 or (digits < 4 and not has_sep):
        return None
    cleaned = t.translate(CONFUSABLE)
    letters_left = sum(c.isalpha() for c in cleaned)
    if letters_left > 1 or not re.fullmatch(r"[\w.\-/]+", cleaned):
        return None   # one unknown letter is kept, so the entry shows up as "not readable"
    if digits < 0.6 * len(t.replace(".", "").replace("-", "").replace("/", "")):
        return None
    return cleaned


def parse_date(text, today):
    """(date, how): how = exact | rebuilt | no_dots | year | ambiguous | invalid"""
    m = re.fullmatch(r"(\d{1,2})[./\-](\d{1,2})[./\-](\d{4})\d", text)   # e.g. 15.10.20260 (one digit too many)
    if m:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))), "rebuilt"
        except ValueError:
            return None, "invalid"
    m = EXACT_DATE.match(text)
    if m:
        try:
            return date(_year(m.group(3), today), int(m.group(2)), int(m.group(1))), "exact"
        except ValueError:
            return None, "invalid"
    digits = re.sub(r"\D", "", text)
    if re.fullmatch(r"(19|20)\d\d", text) and 1900 <= int(text) <= today.year:
        return None, "year"
    if not 4 <= len(digits) <= 8:
        return None, "invalid"
    options = set()
    for dl in (1, 2):
        for ml in (1, 2):
            yl = len(digits) - dl - ml
            if yl not in (2, 4):
                continue
            try:
                c = date(_year(digits[dl + ml:], today), int(digits[dl:dl + ml]), int(digits[:dl]))
            except ValueError:
                continue
            if 1900 <= c.year and c <= today:
                options.add(c)
    if len(options) == 1:
        return options.pop(), ("rebuilt" if re.search(r"[./\-]", text) else "no_dots")
    if len(options) > 1:
        return sorted(options)[0], "ambiguous"
    return None, "invalid"


# ---------------------------------------------------------------------------
# 4. Pages: split a two-page photo, find headings and personal-data pages
# ---------------------------------------------------------------------------
def split_pages(pieces, width, height):
    two = os.environ.get("SPLIT", "auto") != "0" and width >= 1.15 * height
    for p in pieces:
        p["page"] = 2 if two and cx(p) >= width / 2 else 1
    return 2 if two else 1


def is_header(text, words):
    """A table header cell: one of words, allowing an OCR slip ('Impfstott')"""
    word = re.sub(r"[^a-zäöüéèà]", "", text.lower())
    return any(word == w or (len(w) >= 6 and difflib.SequenceMatcher(None, word, w).ratio() >= 0.8)
               for w in words)


def page_info(pieces, page, height):
    mine = [p for p in pieces if p["page"] == page]
    text = " ".join(p["text"].lower() for p in mine)
    # A vaccination table on the page: one small printed header is often not read, so any of them
    # counts (the certificate has the personal data block under its table)
    compact = re.sub(r"\s+", "", text)
    has_table = (any(p["text"].strip().lower() in DATE_HEADERS or is_header(p["text"], VACCINE_HEADERS)
                     for p in mine)
                 or any(t in compact for t in TABLE_TITLES))
    personal =sum(w in text for w in PERSONAL_WORDS) >= 2 and not has_table
    heading_group = None
    top = sorted([p for p in mine if cy(p) < 0.3 * height], key=cy)[:3]   # page title + subtitle
    for p in top:
        g, n = decide_group(vaccine_matches(p["text"]))
        if g in CORE or (g == "other" and n not in WEAK):   # e.g. "Masern - Mumps - Röteln" page
            heading_group = g
            break
    return personal, heading_group


# ---------------------------------------------------------------------------
# 5. Build entries: one per date, vaccine = name in the same table row
# ---------------------------------------------------------------------------
def analyse(pieces, width, height, today):
    pages = split_pages(pieces, width, height)
    h = sorted(p["y2"] - p["y1"] for p in pieces)[len(pieces) // 2] if pieces else 20
    entries, ignored, dob = [], [], None

    for page in range(1, pages + 1):
        personal, heading = page_info(pieces, page, height)
        mine = [p for p in pieces if p["page"] == page]

        cands = []
        for p in mine:
            cleaned = date_like(p["text"])
            if cleaned:
                cands.append((p, cleaned))
            else:  # a date inside text, e.g. "nächste: 19.11.2026"
                m = EMBEDDED_DATE.search(p["text"])
                if m and not any(w in p["text"].lower() for w in NOT_A_DATE_WORDS):
                    cands.append((p, m.group(0)))
        if personal:
            for p, c in cands:
                row = " ".join(q["text"].lower() for q in mine if abs(cy(q) - cy(p)) < 0.8 * h)
                if dob is None and any(w in row for w in BIRTH_WORDS):
                    d0, how0 = parse_date(c, today)
                    if d0 and how0 == "exact":
                        dob = d0
                ignored.append({"page": page, "text": p["text"], "reason": "personal data page (e.g. date of birth)"})
            continue
        # Rows with name / birth date / "next vaccination" labels are not vaccinations
        kept = []
        for p, c in cands:
            row = " ".join(q["text"].lower() for q in mine if abs(cy(q) - cy(p)) < 0.8 * h)
            if any(w in row for w in BIRTH_WORDS):
                d0, how0 = parse_date(c, today)
                if dob is None and d0 and how0 == "exact":
                    dob = d0
                ignored.append({"page": page, "text": p["text"], "reason": "date of birth"})
            else:
                kept.append((p, c))
        cands = kept
        if not cands:
            continue

        # Layout: is the vaccine column left of the date column (official BAG certificate) or right of it?
        date_hdr = [p for p in mine if p["text"].strip().lower() in DATE_HEADERS]
        # an OCR slip in the header ('Impfstott' on a blurry photo) must not flip the layout
        vac_hdr = [p for p in mine if p["text"].strip().lower().startswith(VACCINE_HEADERS)
                   or is_header(p["text"], VACCINE_HEADERS)]
        name_left = bool(date_hdr and vac_hdr and cx(vac_hdr[0]) < cx(date_hdr[0]))

        # Keep only candidates in the date column
        col_x = sorted(cx(p) for p, _ in cands)[len(cands) // 2]
        cands = [(p, c) for p, c in cands if abs(cx(p) - col_x) < 0.08 * width]
        cands.sort(key=lambda pc: cy(pc[0]))

        if not (date_hdr and vac_hdr) and len(cands) >= 2:
            # A header was not read (blurry photo): look where the vaccine names of the date rows are.
            # Only when clearly most of them are left of the dates (the official certificate)
            y_a, y_b = cy(cands[0][0]) - h, cy(cands[-1][0]) + h
            sides = [cx(p) < col_x for p in mine if y_a <= cy(p) <= y_b and abs(cx(p) - col_x) >= 0.08 * width
                     and vaccine_matches(p["text"])]
            name_left = len(sides) >= 2 and sum(sides) >= 0.75 * len(sides)
        if name_left:
            heading = None      # every row has its own vaccine name, never guess it from the page title

        # skip page titles: below the 'Impfstoff' header when there is one, else below the top 20 %
        names_from = vac_hdr[0]["y2"] if name_left and vac_hdr else \
            cy(cands[0][0]) - 3 * h if name_left else 0.2 * height
        names = [p for p in mine if vaccine_matches(p["text"]) and cy(p) > names_from]
        for i, (d, cleaned) in enumerate(cands):
            top = (cy(cands[i - 1][0]) + cy(d)) / 2 if i > 0 else cy(d) - 3 * h
            bottom = (cy(d) + cy(cands[i + 1][0])) / 2 if i + 1 < len(cands) else cy(d) + 3 * h
            if name_left:
                in_row = [n for n in names if top <= cy(n) < bottom and cx(n) < d["x1"]]
                if in_row:
                    # the name at the same height as the date; a second line of the same name (e.g.
                    # "DTPa-IPV-HepB+Hib" under "Infanrix hexa") is kept, the next row's name is not
                    best = min(abs(cy(n) - cy(d)) for n in in_row)
                    in_row = [n for n in in_row if abs(cy(n) - cy(d)) <= best + 0.5 * h]
                    in_row.sort(key=lambda n: abs(cy(n) - cy(d)))
            else:
                in_row = [n for n in names if top <= cy(n) < bottom and n["x1"] > d["x1"]]
                in_row.sort(key=lambda n: n["x1"])       # vaccine column comes before the stamps
            matches = [m for n in in_row for m in vaccine_matches(n["text"])]
            group, name = decide_group(matches, heading)
            flags = []
            name_piece = next((n for n in in_row if vaccine_matches(n["text"])), None)
            # No name read for this date: the vaccine stays empty. It is never copied from the date
            # above or from the page heading, the pharmacist chooses it
            dt, how = parse_date(cleaned, today)
            row_text = " ".join(n["text"] for n in mine if top <= cy(n) < bottom).lower()
            e = {"page": page, "date_text": d["text"], "date": dt, "group": group, "name": name,
                 "name_text": name_piece["text"] if name_piece else None,
                 "box": [min([d["x1"]] + [n["x1"] for n in in_row]) if name_left else d["x1"], top,
                         width if page == 2 or pages == 1 else width / 2, bottom],
                 "flags": flags, "problem": None, "how": how, "score": d["score"],
                 "date_box": [d["x1"], d["y1"], d["x2"], d["y2"]], "checks": []}

            if any(w in row_text for w in NOTE_WORDS) or "nächste" in d["text"].lower():
                e["problem"] = "note (next/planned date), not counted"
            elif how == "year":
                e["problem"] = f"only the year is written ({cleaned}), please enter the full date"
            elif how in ("invalid",):
                e["problem"] = f"date not readable ('{d['text']}')"
            elif how == "ambiguous":
                e["problem"] = f"date unclear ('{d['text']}'), several readings possible"
            elif how == "no_dots":
                e["problem"] = f"date written without dots ('{d['text']}'), maybe {dt:%d.%m.%Y}? please confirm"
            elif how == "rebuilt":
                e["problem"] = f"dots missing ('{d['text']}'), maybe {dt:%d.%m.%Y}? please confirm"
            elif dt > today:
                e["problem"] = "date in the future (probably a 'next dose' note), not counted"
            elif d["score"] < MIN_SCORE:
                e["problem"] = f"OCR unsure about the date (confidence {d['score']:.2f})"
            elif group is None:   # last: this problem alone means the date itself was read well
                e["problem"] = NO_NAME
            entries.append(e)

    # Plausibility checks: they flag, they never correct
    for e in entries:
        if dob and e["date"] and e["problem"] is None and e["date"] < dob:
            e["problem"] = f"date is before the date of birth ({dob:%d.%m.%Y})"
            e["checks"].append("before_birth")
    for page in range(1, pages + 1):
        prev = None
        for e in sorted([x for x in entries if x["page"] == page and x["date"] and x["problem"] is None],
                        key=lambda x: x["date_box"][1]):
            if prev and (prev["date"] - e["date"]).days > 31:   # earlier than the entry above it
                for x in (prev, e):
                    if "out_of_order" not in x["checks"]:
                        x["checks"].append("out_of_order")
                        x["flags"].append("date out of order with the entry above/below, please check")
            prev = e

    mark_duplicates(entries)
    return entries, ignored, pages, dob


# ---------------------------------------------------------------------------
# Second reader (independent, sees only the cut-out date)
#   default : PaddleOCR PP-OCRv6 (ONNX Runtime, files in the 'models' folder)
#   $env:PADDLE_MODEL="v5"     older PaddleOCR model
#   $env:SECOND_READER="glm"   fallback: GLM-OCR via Ollama
# ---------------------------------------------------------------------------
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
SECOND_MODEL = os.environ.get("SECOND_MODEL", "glm-ocr")
TIMEOUT = float(os.environ.get("SECOND_TIMEOUT", "20"))

DATE_PROMPT = ("This image shows one handwritten date from a vaccination booklet. "
               "Write the date exactly as it is written, characters only, for example 3.4.15 or 08.05.2015. "
               "Do not correct or complete it. If it cannot be read, write UNREADABLE.")


class SecondReaderError(Exception):
    pass


class OllamaReader:
    """Reads one cut-out with a local Ollama model. Returns (text, seconds)."""

    def __init__(self, model=SECOND_MODEL):
        if "cloud" in model.lower():
            raise ValueError(f"'{model}' looks like a cloud model. Only local models are allowed.")
        self.model = model
        self.name = f"ollama:{model}"

    def _prompt(self):
        return "Text Recognition:" if "glm-ocr" in self.model else DATE_PROMPT

    def read(self, crop_img):
        buf = io.BytesIO()
        crop_img.convert("RGB").save(buf, format="PNG")
        payload = {
            "model": self.model, "prompt": self._prompt(), "stream": False, "keep_alive": "30m",
            "images": [base64.b64encode(buf.getvalue()).decode()],
            "options": {"temperature": 0, "num_predict": 24},   # a date is short: stop early
        }
        req = urllib.request.Request(f"{OLLAMA_URL}/api/generate", data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                text = json.loads(r.read())["response"]
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise SecondReaderError(f"Model '{self.model}' is not installed. Run: ollama pull {self.model}") from exc
            raise SecondReaderError(f"Ollama error {exc.code}") from exc
        except Exception as exc:
            raise SecondReaderError("Ollama is not reachable or took too long") from exc
        return text.strip().splitlines()[0].strip() if text.strip() else "", time.perf_counter() - t0

    def warm_up(self, sample_img):
        """The first call loads the model into memory (slow). Do it once before timing anything."""
        try:
            self.read(sample_img)
        except SecondReaderError:
            pass


class PaddleRecReader:
    """PaddleOCR text-line recognition (PP-OCRv5 / PP-OCRv6) run with ONNX Runtime.

    - A different, newer model than the first reader (RapidOCR uses PP-OCRv3), for independence.
    - Only recognition: it reads the cut-out date, it never sees the first reader's result.
    - Loaded once and kept in memory; no download, no internet (model files in the 'models' folder).
    """

    MODELS = {
        "v5": ("ppocrv5_rec.onnx", "ppocrv5_dict.txt"),
        "v6": ("ppocrv6_small_rec.onnx", "ppocrv6_dict.txt"),
    }

    def __init__(self, version=None, threads=None):
        import numpy as np
        import onnxruntime as ort
        self.np = np
        version = version or os.environ.get("PADDLE_MODEL", "v6")
        model_file, dict_file = self.MODELS[version]
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")
        model_path, dict_path = os.path.join(folder, model_file), os.path.join(folder, dict_file)
        if not os.path.exists(model_path):
            raise SecondReaderError(f"Model file missing: {model_path}")
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = int(threads or os.environ.get("PADDLE_THREADS") or OCR_THREADS)
        self.session = ort.InferenceSession(model_path, opts, providers=["CPUExecutionProvider"])
        self.input_name = self.session.get_inputs()[0].name
        with open(dict_path, encoding="utf-8") as f:
            chars = [line.rstrip("\r\n") for line in f]
        self.chars = ["<blank>"] + chars + [" "]            # CTC: index 0 = blank, space at the end
        self.name = f"paddleocr:PP-OCR{version}"

    def _prepare(self, crop_img):
        np = self.np
        rgb = np.asarray(crop_img.convert("RGB"), dtype=np.float32)
        bgr = rgb[:, :, ::-1]
        h, w = bgr.shape[:2]
        target_h = 48
        new_w = max(1, int(np.ceil(target_h * w / h)))
        from PIL import Image
        resized = np.asarray(Image.fromarray(bgr.astype("uint8")).resize((new_w, target_h), Image.BILINEAR),
                             dtype=np.float32)
        width = max(new_w, 320)                             # same padding as PaddleOCR (48 x 320 minimum)
        x = np.zeros((3, target_h, width), dtype=np.float32)
        x[:, :, :new_w] = (resized.transpose(2, 0, 1) / 255.0 - 0.5) / 0.5
        return x[None]

    def read(self, crop_img):
        t0 = time.perf_counter()
        probs = self.session.run(None, {self.input_name: self._prepare(crop_img)})[0][0]
        idx = probs.argmax(axis=1)
        text, last = [], 0
        for i in idx:                                       # CTC decoding: drop repeats and blanks
            if i != last and i != 0 and i < len(self.chars):
                text.append(self.chars[i])
            last = i
        return "".join(text).strip(), time.perf_counter() - t0

    def warm_up(self, sample_img):
        self.read(sample_img)


class FixedReader:
    """Stand-in for tests: returns prepared answers in order (no model needed)."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.name = "fixed"

    def read(self, crop_img):
        return (self.answers.pop(0) if self.answers else "UNREADABLE"), 0.0

    def warm_up(self, sample_img):
        pass


_READER = None


def make_second_reader():
    """Second reader, created once and kept loaded.
    SECOND_READER = paddle (default, PaddleOCR PP-OCRv6) | glm (fallback: GLM-OCR via Ollama)"""
    global _READER
    if _READER is None:
        kind = os.environ.get("SECOND_READER", "paddle").lower()
        if kind == "paddle":
            _READER = PaddleRecReader()
        else:
            _READER = OllamaReader(os.environ.get("SECOND_MODEL", SECOND_MODEL))
    return _READER


def mark_duplicates(entries):
    """Same vaccine on the same date = one dose (for 'other', only if it's the same product)."""
    seen = set()
    for e in entries:
        if e["problem"] is None:
            key = (e["group"], e["date"], e["name"] if e["group"] == "other" else "")
            if key in seen:
                e["problem"] = "duplicate, counted once"
            seen.add(key)


# ---------------------------------------------------------------------------
# 6. Second reading: which dates, and how to compare
# ---------------------------------------------------------------------------
def select_for_check(e, latest_ids):
    """Reasons why this date should get a second, independent reading (empty = no need)."""
    reasons = []
    if e["how"] in ("invalid", "ambiguous", "rebuilt", "no_dots"):
        reasons.append(f"unclear date format ({e['how']})")
    if e["score"] < LOW_CONF:
        reasons.append(f"low OCR confidence ({e['score']:.2f})")
    if e["date"] and e["problem"] and "future" in e["problem"]:
        reasons.append("date in the future")
    if "before_birth" in e["checks"]:
        reasons.append("date before birth")
    if "out_of_order" in e["checks"]:
        reasons.append("chronology")
    if CHECK_LATEST and id(e) in latest_ids:
        reasons.append("latest dose of this vaccine (decides the status)")
    if e["how"] == "year" or (e["problem"] and ("note" in e["problem"] or "duplicate" in e["problem"])):
        return []             # nothing more to read, or not a dose anyway
    return reasons


def _tidy(text):
    """Remove formatting noise around a date (never digits): an X mark of the next column glued on,
    a trailing dot, a doubled dot, spaces inside a month date."""
    t = (text or "").strip()
    t = re.sub(r"[xX×]+$", "", t).rstrip(".").strip()
    t = re.sub(r"\.{2,}", ".", t)
    return t


def compare(primary_date, second_text, today):
    """-> (status, second_date). Never picks a winner: disagreement goes to the pharmacist."""
    cleaned = date_like(_tidy(second_text))
    if not second_text or "unreadable" in second_text.lower() or not cleaned:
        return "unreadable", None
    d2, how2 = parse_date(cleaned, today)
    if d2 is None or how2 != "exact":
        return "unreadable", d2
    if primary_date is None:
        return "disagreement", d2
    return ("agreement" if d2 == primary_date else "disagreement"), d2


def verify(entries, img, today, mode, reader=None, dob=None):
    """Second reading for selected dates. Adds verification fields; may move entries to 'unclear'.
    Never picks a winner between two different readings: the pharmacist decides."""
    for e in entries:
        e.update(ocr_secondary=None, verification_status="not_checked", check_reasons=[], second_seconds=0.0,
                 suggestions=[])
        if e["problem"] and e["date"] and e["how"] in ("rebuilt", "no_dots", "ambiguous"):
            e["suggestions"].append({"date": e["date"].isoformat(), "from": "first reader (dots added)"})
    if mode == "off" or img is None:
        return 0.0
    latest = {}
    for e in entries:
        if e["problem"] is None and e["date"]:
            k = e["group"]
            if k not in latest or e["date"] > latest[k]["date"]:
                latest[k] = e
    latest_ids = {id(e) for e in latest.values()}
    if reader is None:
        reader = make_second_reader()
    spent = 0.0
    for e in entries:
        e["would_select"] = select_for_check(e, latest_ids)
        reasons = e["would_select"] if mode == "selective" else ["development mode: every date"]
        if not reasons or e["how"] == "year":
            continue
        e["check_reasons"] = reasons
        if spent > SECOND_BUDGET:
            e["verification_status"] = "manual_review"
            e["flags"].append("no time left for a second reading, please check")
            continue
        crops = date_crops(img, e["date_box"])
        try:
            text, secs = reader.read(crops[0])
        except Exception as exc:           # second reader missing or down: never pretend it was checked
            e["verification_status"] = "manual_review"
            e["flags"].append(f"second reading not possible ({exc}), please check")
            continue
        spent += secs
        rebuilt = e["how"] in ("rebuilt", "no_dots") and e["date"] is not None
        primary = e["date"] if (e["how"] == "exact" or rebuilt) else None
        status, d2 = compare(primary, text, today)
        readings = [text]
        real_models = isinstance(reader, PaddleRecReader)     # test stand-ins give one answer per date
        if status != "agreement" and real_models:
            # Second look with a wider, flatter cut-out: on a blurry photo the row lines above and below
            # can hide the first digit ('22.APR.2021' read as '2. APR.2021'). Still needs the exact same date
            text_b, secs_b = reader.read(crops[1])
            spent += secs_b
            readings.append(text_b)
            status_b, d2_b = compare(primary, text_b, today)
            if status_b == "agreement" or (status == "unreadable" and status_b != "unreadable"):
                text, secs, status, d2 = text_b, secs + secs_b, status_b, d2_b
        e["second_seconds"] = round(secs, 4)
        e["ocr_secondary"] = text
        e["verification_status"] = status

        if e["problem"] is None and status != "agreement":
            seen = f"'{text}'" if text else "nothing readable"
            e["problem"] = f"two readers disagree: first '{e['date_text']}', second {seen}. Please check"
            e["suggestions"].append({"date": e["date"].isoformat(), "from": "first reader"})

        elif rebuilt and status == "agreement" and _only_format_problem(e):
            # Improvement 1: the first reader had to add dots, the second read the same date on its own
            e["problem"] = None
            e["flags"].append(f"dots missing in '{e['date_text']}', both readers agree on {e['date']:%d.%m.%Y} "
                              "- please confirm")
            e["suggestions"] = []
            _recheck(e, today, dob)

        if e["problem"] is None and status == "agreement" and e["score"] < LOW_CONF and e["date"]:
            # Option C: both readers agree, but the first one was unsure. Two models can make the same
            # mistake (a handwritten 1 with a long upstroke read as 7 by both), so a person confirms it.
            e["verification_status"] = "agreement_low_confidence"
            e["flags"].append(f"both readers read {e['date']:%d.%m.%Y}, but the first reader was unsure "
                              f"({e['score']:.2f}) - please compare the date with the photo")

        if e["problem"] and d2 and status != "agreement" and how_exact(text, today):
            # Improvement 2: the second reading as an extra suggestion (never accepted on its own)
            if all(s["date"] != d2.isoformat() for s in e["suggestions"]):
                e["suggestions"].append({"date": d2.isoformat(), "from": "second reader"})
            e["flags"].append(f"second reader reads {d2:%d.%m.%Y}")

        if real_models and e["problem"] and e["how"] != "exact" and e["problem"].startswith(DATE_PROBLEMS):
            spent += third_reading(e, crops, readings, reader, today, dob)
    mark_duplicates(entries)
    return spent


# Problems that come only from reading the date (not a note, a duplicate, a missing name...)
DATE_PROBLEMS = ("date not readable", "date unclear", "dots missing", "date written without dots",
                 "two readers disagree")
THIRD_READER = os.environ.get("THIRD_READER", "1") == "1"
_THIRD = None


def date_crops(img, box):
    """Two cut-outs of a date: the usual one, and a wider, flatter one (less of the rows above and below)."""
    x1, y1, x2, y2 = box
    h = y2 - y1
    return [img.crop((max(0, x1 - 0.5 * h), max(0, y1 - 0.5 * h), x2 + 0.5 * h, y2 + 0.5 * h)),
            img.crop((max(0, x1 - h), max(0, y1 - 0.3 * h), x2 + h, y2 + 0.3 * h))]


def _digits_inside(short, long):
    """True if the digits of short appear in long in the same order (short only lost digits)."""
    rest = iter(re.sub(r"\D", "", long))
    return all(ch in rest for ch in re.sub(r"\D", "", short))


def _readings(texts, today):
    """Exact dates and dates with only the dots missing, from several readings of one date."""
    exact, dots = {}, {}
    for t in texts:
        cleaned = date_like(_tidy(t))
        if not cleaned:
            continue
        d, how = parse_date(cleaned, today)
        if not d or d > today:
            continue
        if how == "exact":
            exact.setdefault(d, t)
        elif how in ("rebuilt", "no_dots") and len(re.sub(r"\D", "", cleaned)) in (6, 8):
            dots.setdefault(d, t)     # only a whole date with dots missing ('2710.25'), not '15.03' re-split
    return exact, dots


def third_reading(e, crops, second_texts, reader, today, dob):
    """The first reader gave no usable date. A third, different model (PP-OCRv5) reads the date as well.
    Only if the second and third reader each find one and the same full date, and the first reader's digits
    fit inside it (it only lost digits or dots, it does not contradict), is the date taken, with a note for
    the pharmacist. Otherwise their readings are only offered as suggestions. Returns the seconds spent."""
    global _THIRD
    if not THIRD_READER:
        return 0.0
    try:
        if _THIRD is None:
            _THIRD = PaddleRecReader("v5")
        third, spent = [], 0.0
        for c in crops:
            t, s = _THIRD.read(c)
            third.append(t)
            spent += s
        if len(second_texts) < 2:                               # the wider cut-out for the second reader too
            t, s = reader.read(crops[1])
            second_texts = second_texts + [t]
            spent += s
    except Exception:
        return 0.0
    exact2, dots2 = _readings(second_texts, today)
    exact3, dots3 = _readings(third, today)
    if len(exact2) == 1 and set(exact2) == set(exact3):
        d = next(iter(exact2))
        if _digits_inside(e["date_text"], exact2[d]) and _digits_inside(e["date_text"], exact3[d]):
            first = e["date_text"]
            e.update(date=d, how="exact", problem=None, suggestions=[], verification_status="agreement_other_readers",
                     ocr_secondary=exact2[d])
            e["flags"].append(f"the first reader read '{first}', two other readers both read {d:%d.%m.%Y} "
                              "- please compare the date with the photo")
            _recheck(e, today, dob)
            if e["problem"] is None and dob and d < dob:
                e["problem"] = f"date is before the date of birth ({dob:%d.%m.%Y})"
            return spent
    for found, source in ((exact2, "second reader"), (exact3, "third reader"),
                          (dots2, "second reader (dots added)"), (dots3, "third reader (dots added)")):
        for d in sorted(found):
            if all(s["date"] != d.isoformat() for s in e["suggestions"]):
                e["suggestions"].append({"date": d.isoformat(), "from": source})
    return spent


def how_exact(text, today):
    cleaned = date_like(text or "")
    return bool(cleaned) and parse_date(cleaned, today)[1] == "exact"


def _only_format_problem(e):
    """True if the entry was unclear ONLY because of the missing dots (not a note, not low confidence...)."""
    p = e["problem"] or ""
    return p.startswith("dots missing") or p.startswith("date written without dots")


def _recheck(e, today, dob):
    """The same checks a normal date gets, after a rebuilt date was accepted."""
    if e["date"] > today:
        e["problem"] = "date in the future (probably a 'next dose' note), not counted"
    elif dob and e["date"] < dob:
        e["problem"] = f"date is before the date of birth ({dob:%d.%m.%Y})"
    elif e["score"] < MIN_SCORE:
        e["problem"] = f"OCR unsure about the date (confidence {e['score']:.2f})"
    elif e["group"] is None:
        e["problem"] = NO_NAME


# ---------------------------------------------------------------------------
# 7. Result for the team
# ---------------------------------------------------------------------------
def prepare(path):
    """The steps every layout needs, done once per photo: load it, check blur and darkness,
    read all text with the first reader, turn it if it is sideways or upside down."""
    t0 = time.perf_counter()
    img = load_image(path)
    warnings, measures = check_image(img)
    t1 = time.perf_counter()
    pieces = run_ocr(img)
    img, pieces, turned = fix_orientation(img, pieces)
    if turned:
        warnings.append(f"The photo was {'upside down' if turned == 180 else 'sideways'} "
                        "and was turned automatically.")
    return {"img": img, "pieces": pieces, "warnings": warnings, "measures": measures, "turned": turned,
            "t_check": t1 - t0, "t_ocr": time.perf_counter() - t1}


def read_booklet(path, today=None, pieces_cache=None, verify_mode=None, second_reader=None, prepared=None):
    """Read a booklet photo. Returns:
      history: entries that passed all checks (pharmacist still glances over them)
      unclear: entries found but NOT usable until the pharmacist checks them (with a reason)
      ignored: dates that are not vaccinations (e.g. date of birth)
    vaccine keys: influenza, covid19, tbe, zoster, dt, pneumococcal, other
    Each entry also has: ocr_primary, ocr_secondary, verification_status
    (not_checked | agreement | disagreement | unreadable | invalid | manual_review), requires_manual_review.
    """
    today = today or date.today()
    mode = verify_mode or VERIFY
    t0 = time.perf_counter()
    img = None
    warnings, measures, turned = [], {}, 0
    if prepared:
        img, pieces = prepared["img"], [dict(p) for p in prepared["pieces"]]
        warnings, measures, turned = list(prepared["warnings"]), prepared["measures"], prepared["turned"]
        width, height = img.width, img.height
        t0 -= prepared["t_check"] + prepared["t_ocr"]          # count the shared steps in the total time
    elif pieces_cache:
        pieces, width, height = pieces_cache
        pieces = [dict(p) for p in pieces]
        if mode != "off" and os.path.exists(path):
            img = load_image(path)
    else:
        img = load_image(path)
        warnings, measures = check_image(img)
        pieces = run_ocr(img)
        img, pieces, turned = fix_orientation(img, pieces)
        width, height = img.width, img.height
        if turned:
            warnings.append(f"The photo was {'upside down' if turned == 180 else 'sideways'} "
                            "and was turned automatically.")
    warnings += check_layout(pieces, width, height)
    t_ocr = time.perf_counter() - t0
    t = time.perf_counter()
    entries, ignored, pages, dob = analyse(pieces, width, height, today)
    t_rows = time.perf_counter() - t
    t_second = verify(entries, img, today, mode, second_reader, dob)
    warnings += hidden_dates(pieces, entries, height)
    if not entries:
        warnings.append("No vaccination entries could be read from this photo. This does NOT mean there are "
                        "none: please retake the photo or check the booklet by hand.")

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
                "suggestions": e["suggestions"]}
        if e["problem"] is None:
            item["needs_confirmation"] = bool(e["flags"])
            item["requires_manual_review"] = bool(e["flags"]) or status in ("manual_review", "disagreement", "unreadable")
            history.append(item)
        else:
            item["reason"] = e["problem"]
            item["requires_manual_review"] = True
            unclear.append(item)
    quality = {"ok": not warnings, "warnings": warnings, "turned_by_degrees": turned, "measures": measures}
    return {"photo_quality": quality, "history": history, "unclear": unclear, "ignored": ignored, "pages": pages,
            "date_of_birth": dob.isoformat() if dob else None, "verify_mode": mode,
            "dates_checked_twice": sum(1 for e in entries if e["ocr_secondary"] is not None),
            "seconds": round(time.perf_counter() - t0, 2),
            "seconds_detail": {"ocr": round(t_ocr, 2), "rows": round(t_rows, 2),
                               "second_reader": round(t_second, 2), "x_marks": 0.0}}


def tbe_status(history, today):
    doses = sorted({date.fromisoformat(h["date"]) for h in history if h["vaccine"] == "tbe"})
    if not doses:
        return "information missing (no clear entry found; not the same as 'not vaccinated')"
    if len(doses) < TBE_DOSES:
        return f"catch-up needed ({len(doses)} of {TBE_DOSES} doses)"
    last = doses[-1]
    try:
        due = last.replace(year=last.year + TBE_YEARS)
    except ValueError:
        due = last.replace(year=last.year + TBE_YEARS, day=28)
    calc = f"last dose {last:%d.%m.%Y} + {TBE_YEARS} years = {due:%d.%m.%Y}"
    return f"booster due ({calc})" if due <= today else f"up to date ({calc})"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    path, today = sys.argv[1], date.today()
    mode = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--verify=")), None)
    try:
        res = read_booklet(path, today, verify_mode=mode)
    except ImportError:
        print("RapidOCR is not installed. Run:  python -m pip install rapidocr_onnxruntime")
        return
    if "--json" in sys.argv:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    sd = res["seconds_detail"]
    print(f"\n{path}: {res['pages']} page(s), {res['seconds']:.1f} s "
          f"(OCR {sd['ocr']:.1f} s, second reader {sd['second_reader']:.1f} s for {res['dates_checked_twice']} dates, "
          f"mode '{res['verify_mode']}')")
    for w in res["photo_quality"]["warnings"]:
        print(f"  ! PHOTO: {w}")
    print("\nOK (passed all checks - pharmacist still glances over them):")
    for h in res["history"]:
        conf = "  [please confirm: " + "; ".join(h["notes"]) + "]" if h["needs_confirmation"] else ""
        check = f"  [2nd reader: '{h['ocr_secondary']}' -> {h['verification_status']}]" if h["ocr_secondary"] is not None else ""
        print(f"  p{h['page']}  {h['date']}  {h['vaccine']:<13} read as '{h['read_as']}', name '{h['name_read'] or '-'}'{check}{conf}")
    print("\n?? Unclear (not used until the pharmacist checks):")
    for u in res["unclear"] or [{"page": "-", "read_as": "none", "vaccine": "", "reason": ""}]:
        print(f"  p{u['page']}  '{u['read_as']}'  {u['vaccine'] or '-':<13} {u['reason']}")
        for sug in u.get("suggestions", []):
            print(f"        suggestion: {date.fromisoformat(sug['date']):%d.%m.%Y}  (from {sug['from']})")
    if res["ignored"]:
        print("\nIgnored (not vaccinations):")
        for i in res["ignored"]:
            print(f"  p{i['page']}  '{i['text']}'  {i['reason']}")
    print(f"\nTBE status (test only): {tbe_status(res['history'], today)}")
    if "--boxes" in sys.argv:
        img = load_image(path)
        draw = ImageDraw.Draw(img)
        for h in res["history"]:
            draw.rectangle(h["box"], outline="green", width=3)
        for u in res["unclear"]:
            draw.rectangle(u["box"], outline="red", width=3)
        out = os.path.splitext(path)[0] + "_boxes.jpg"
        img.save(out)
        print(f"Saved {out} (green = OK, red = unclear)")


if __name__ == "__main__":
    main()
