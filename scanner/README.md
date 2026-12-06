# Booklet reader

Reads photos of paper vaccination records on this computer. The app calls it from `UI/server.py`;
this page explains how to call it from other code.

## What it does

Input: one photo of a vaccination booklet page (jpg/png).
Output: a Python dictionary listing the vaccinations it found (date + vaccine type), plus clear flags
for everything uncertain. It **does not** calculate vaccination status (up to date / booster due);
that is the job of the rules part of the app, which uses this output.

It handles two layouts automatically:
- `"booklet"`: older Swiss booklets (date first, vaccine name next to it, sometimes two pages per photo)
- `"certificate"`: official BAG vaccination certificate (one row per vaccine, X marks per disease)

Everything runs locally on the laptop. Nothing is uploaded, nothing is saved to disk.

## Files (all in the same folder)

```
vaccination_reader.py    <- the only file the app calls
certificate_reader.py    (used by vaccination_reader)
booklet_scanner.py       (used by both)
models/                  second-reader model files - REQUIRED, must sit next to the .py files
   ppocrv6_small_rec.onnx, ppocrv6_dict.txt, ppocrv5_rec.onnx, ppocrv5_dict.txt
```

## Setup (once per computer)

```
python -m pip install rapidocr_onnxruntime onnxruntime opencv-python numpy Pillow
```
Tested with Python 3.13 and 3.14. Check it works:
```
python -c "import rapidocr_onnxruntime, onnxruntime, cv2, numpy, PIL, os; print('ok', os.listdir('models'))"
python vaccination_reader.py some_photo.jpg
```

## How to call it

```python
from vaccination_reader import read

result = read("photo.jpg")                 # today's date is used for date plausibility checks
# result = read("photo.jpg", today=date(2026, 12, 5))   # optional: fixed "today"
```

- The models load on the first call (about 1 s) and stay loaded. Import once at app start, not per request.
- Time per photo: about 3–6 s on a normal laptop (90 % of it is the first OCR reader).
  4 photos take about 20 s. If the app reads several photos, call `read()` once per photo.
- Photos: the app saves the uploaded photo to a temporary file, calls `read()`, and **deletes the file
  right after** (use `try/finally`). Do not keep the photo or the result on disk.

```python
import os, tempfile
from vaccination_reader import read

def read_uploaded_photo(photo_bytes):
    fd, path = tempfile.mkstemp(suffix=".jpg")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(photo_bytes)
        return read(path)
    finally:
        os.remove(path)          # the photo never stays on disk
```

## The result

```python
{
  "layout": "certificate",             # "booklet" | "certificate" | "unknown" (almost no text found)
  "layout_reasons": [...],             # why that layout was chosen
  "photo_quality": {
      "ok": False,
      "warnings": ["The photo is blurry. Please hold still and retake it."],   # show these to the user
      "turned_by_degrees": 0, "measures": {"sharpness": 53.4, "brightness": 179.0}},
  "history":  [ ...entries... ],       # passed all checks
  "unclear":  [ ...entries... ],       # NOT usable until the pharmacist checks them
  "ignored":  [ {"text": "01.02.96", "reason": "date of birth", ...} ],   # not vaccinations
  "date_of_birth": "1996-02-01" or None,
  "page_type": "basis" | "other" | None, "columns_found": True,           # certificate only
  "pages": 1, "verify_mode": "all", "dates_checked_twice": 11,
  "seconds": 4.6, "seconds_detail": {"ocr": 4.0, "rows": 0.2, "second_reader": 0.1, "x_marks": 0.2}
}
```

Every entry in `history` and `unclear` has the same fields, whatever the layout:

| Field | Meaning |
|---|---|
| `vaccine` | `"dt"` (diphtheria/tetanus, also pertussis/polio combinations), `"pneumococcal"`, `"tbe"`, `"zoster"`, `"influenza"`, `"covid19"`, `"other"` (MMR, hepatitis, HPV, meningococcal, varicella...), or `None` if unknown |
| `date` | `"YYYY-MM-DD"`, or `None` if not readable |
| `read_as` | the date exactly as written on the photo (show this to the pharmacist) |
| `name_read` | the vaccine name as written (e.g. `"Infanrix hexa"`), or `None` |
| `components` | certificate only: diseases with an X, e.g. `["diphtheria", "tetanus", "pertussis", "polio"]`; `[]` for the old booklets. Free columns are `free_1`...`free_5` (often handwritten "Grippe"/"Covid") |
| `vaccine_check` | certificate only: `"agreement"` = name and X marks match exactly; other values = not confirmed by the X marks |
| `notes` | list of things the pharmacist must confirm, e.g. `"both readers read 14.06.2007, but the first reader was unsure (0.78) - please compare the date with the photo"` |
| `needs_confirmation` / `requires_manual_review` | `True` if the pharmacist must look at this entry |
| `reason` | only in `unclear`: why it is not usable (e.g. `"two readers disagree: ..."`) |
| `suggestions` | only in `unclear`: possible dates, e.g. `[{"date": "1996-06-02", "from": "first reader"}]`, **never accept automatically**; the pharmacist picks one or types the date |
| `ocr_primary`, `ocr_secondary`, `verification_status` | the two independent readings of the date and whether they agree |
| `box` | position on the photo (pixels, photo scaled to max 1600 px), to show a crop to the pharmacist |
| `page` | 1 or 2 (two-page photos of the old booklets) |

## Rules the app MUST keep

1. **Use only `history` for calculations.** Entries in `unclear` count only after the pharmacist confirms
   or corrects them in the app.
2. **Show every entry with `requires_manual_review = True` with its `notes`** and ideally the photo crop
   (`box`), so the pharmacist can compare. Do not hide these notes.
3. **Never auto-correct a date or auto-pick a suggestion.** The pharmacist decides.
4. **Show `photo_quality.warnings`** (e.g. "too dark, retake") to the user, ideally before continuing.
5. **"Not found" is not "not vaccinated".** If a vaccine is missing from `history`, the status is
   "information missing", not "never vaccinated".
6. **Several photos of one booklet:** call `read()` for each photo and merge the `history` lists. The same
   vaccine on the same date from two photos is one dose (remove duplicates by `(vaccine, date)`).
7. **Privacy:** fictional test data only; no photo and no result stored on disk; nothing sent to the internet.

## Example: turning the result into a simple list for the rules part

```python
def vaccinations_for_rules(results):
    """results = list of read() results (one per photo). Returns confirmed doses + what needs the pharmacist."""
    doses, to_check, photo_warnings = set(), [], []
    for r in results:
        photo_warnings += r["photo_quality"]["warnings"]
        for h in r["history"]:
            if h["date"] and h["vaccine"]:
                doses.add((h["vaccine"], h["date"]))
            if h["requires_manual_review"]:
                to_check.append(h)            # usable, but show the notes to the pharmacist
        to_check += r["unclear"]              # NOT in doses until the pharmacist confirms
    return sorted(doses), to_check, photo_warnings
```

## Test results (fictional test booklets)

- 20 photos (12 old booklet, 8 certificate): layout recognised correctly 20/20
- Old booklets: 43 of 68 vaccinations accepted, 0 wrong
- Certificates: 38 of 66 accepted; 1 wrong date (handwritten "01" read as "07" by both readers), which
  carries a "please compare the date with the photo" note
- **Wrong entries without any warning: 0**
- Everything not accepted is in `unclear`, mostly with the correct date as a suggestion
- Blurry photos (e.g. B10) → warning + almost everything in `unclear` (safe, but a better photo helps)

Re-run the tests: `python tests/evaluate_all.py booklets booklets_new`

## Optional settings (environment variables, defaults are the tested ones)

| Variable | Default | Meaning |
|---|---|---|
| `VERIFY` | `all` | `all` = every date read twice (recommended); `selective` = only doubtful dates; `off` = no second reading (not for real use) |
| `LOW_CONF` | `0.80` | below this first-reader confidence, agreeing dates get a "please confirm" note |
| `SHARP_MIN` / `DARK_MAX` | `60` / `100` | limits for the "blurry" / "too dark" warnings |
| `SECOND_READER` | `paddle` | second reader (`glm` = fallback through a local Ollama model, slower) |

## Optional add-on: vaccination-record scanning (`record_scan.py`)

A separate, opt-in reader for one page of the official certificate (BAG form, *Basisimpfungen* /
*Andere Impfungen*), read cell by cell. It runs **only when it is called**: `read()` above, its result
format and the app's `/api/scan` are unchanged and never call it. The app offers it as its own endpoint,
`POST /api/scan-record` (`{"image": "data:image/...;base64,..."}`).

```python
from record_scan import scan_record
result = scan_record("photo.jpg")          # {"vaccination_record_scan": {...}}
```
```
python record_scan.py photo.jpg            # the same as JSON
```

What it does, on a working copy (the photo file is never changed):

1. Finds the page's four outer corners (two independent detections that must agree; a corner on the photo
   border counts as not visible) and corrects perspective and rotation. **If the corners are not found with
   confidence, it returns no rows and says why** (`document_rectified: false`).
2. Finds the table and its template (`"Basic vaccinations"`, `"Other vaccinations"` or `"unknown"`), then
   reads the slanted component headings from the page, left to right, along the measured slant of the
   heading stripes. Handwritten headings (e.g. "Grippe") are kept as read. A column without a readable
   heading gets no invented name: it is reported as `"column 8 (no heading read)"`.
3. Splits the table into rows and cells along its printed lines. Printed lines, shading, written dates and
   the stamp column are not taken for marks.
4. Per row: vaccine name, manufacturer (only when a known manufacturer is written), lot number, date and the
   components with an X. Components come only from X marks, never from the vaccine name.
5. A faint mark, a mark across a cell border or a stamp reaching into a cell becomes an `uncertain_cells`
   entry (`"faint mark"`, `"cell boundary"`, `"unreadable"`), never a guessed X.
6. `date_original` is the date as written. `date_iso` is only filled when day, month and year are all clearly
   readable **and** the independent second reader reads the same date; otherwise it is `null` and a warning
   says why. Missing parts are never filled in. (A two-digit year is read like the rest of the scanner: not
   later than today, e.g. `96` = 1996, `24` = 2024.)
7. Nothing outside the table is reported: no names, addresses, birth dates, stamps or signatures. No medical
   advice.

`review_required` is `true` for every row with an uncertain cell or an uncertain or missing field; the
`warnings` list says what to check per row ("Row 3: date '02.JUNI1996' not normalised: ...").

Result (shape fixed):

```json
{"vaccination_record_scan": {
   "template": "Basic vaccinations", "document_rectified": true,
   "rows": [{"row": 1, "vaccine_name": "Infanrix hexa", "manufacturer": null, "lot_number": null,
             "date_original": "4.4.96", "date_iso": "1996-04-04",
             "components_marked": ["Diphtherie-Diphtheria", "Starrkrampf-Tetanus", "..."],
             "uncertain_cells": [], "review_required": false}],
   "warnings": []}}
```

Checked on the certificate photos (B8, R1, R2; B10 is blurry and is refused): every X reported as marked was
correct. Doubtful cells and dates were flagged instead of guessed. A photo whose page runs off the edge
(R1 page 2) is refused with a request to retake it. Tests: `python -m unittest tests.test_record_scan`
(no OCR needed).
