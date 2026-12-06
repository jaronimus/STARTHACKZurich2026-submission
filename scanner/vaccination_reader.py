"""
vaccination_reader.py - ONE entry point for every vaccination booklet photo.

  python vaccination_reader.py photo.jpg            -> readable result
  python vaccination_reader.py photo.jpg --json     -> the data your program uses
  python vaccination_reader.py photo.jpg --verify=off|selective|all

In your own code:
  from vaccination_reader import read
  result = read("photo.jpg")

What it does, once per photo:
  1. photo check   - too dark? blurry? (asks to retake the photo)
  2. first reader  - reads all text on the photo, turns it if sideways or upside down
  3. layout        - which kind of booklet is it?
                       "booklet"     : older booklets, date first, vaccine written next to it
                       "certificate" : official BAG certificate (one row per vaccine, X marks per disease)
  4. the matching reader reads the rows; every date is read a second time by an independent reader
  5. the same result format for both layouts (see README section in read())

Everything stays on this computer. Nothing is saved.
"""
import json
import re
import sys
from datetime import date

import booklet_scanner as bs
import certificate_reader as cr

# Words printed only on the official certificate (DE / FR / IT), never in the older booklets we tested
CERTIFICATE_WORDS = {
    "komponenten": "'alle Komponenten mit X markieren'", "composant": "'marquer tous les composants'",
    "componenti": "'marcare tutti i componenti'",
    "hersteller": "column 'Hersteller'", "fabricant": "column 'Fabricant'", "produttore": "column 'Produttore'",
    "basisimpfungen": "page 'Basisimpfungen'", "vaccinationsdebase": "page 'Vaccinations de base'",
    "vaccinazionidibase": "page 'Vaccinazioni di base'",
}

# Every entry has these keys, whatever the layout (so your code never has to check which reader ran)
ENTRY_DEFAULTS = {"components": [], "vaccine_check": "no X columns in this layout"}


def detect_layout(pieces):
    """Returns ("certificate" | "booklet", list of reasons). Looks at the printed words of the form
    and at where the vaccine column is (left of the date only on the certificate)."""
    text = re.sub(r"\s+", "", " ".join(p["text"].lower() for p in pieces))
    reasons = [why for word, why in CERTIFICATE_WORDS.items() if word in text]
    date_hdr = [p for p in pieces if p["text"].strip().lower() in bs.DATE_HEADERS]
    vac_hdr = [p for p in pieces if p["text"].strip().lower().startswith(bs.VACCINE_HEADERS)]
    if date_hdr and vac_hdr and bs.cx(vac_hdr[0]) < bs.cx(date_hdr[0]):
        reasons.append("vaccine column left of the date column")
    return ("certificate" if reasons else "booklet"), reasons


def read(path, today=None, verify_mode=None):
    """Read one photo. Result (same for both layouts):
      layout              "booklet", "certificate", or "unknown" (almost no text), layout_reasons: why
      photo_quality       ok, warnings (blurry, dark, cut off, turned, ...), measures
      history             entries that passed all checks (the pharmacist still glances over them)
      unclear             entries NOT usable until the pharmacist checks them, with "reason" and "suggestions"
      ignored             dates that are not vaccinations (e.g. date of birth)
      date_of_birth, pages, verify_mode, dates_checked_twice, seconds, seconds_detail
    Every entry: vaccine (influenza, covid19, tbe, zoster, dt, pneumococcal, other), date (YYYY-MM-DD),
      read_as, name_read, notes, needs_confirmation, requires_manual_review, ocr_primary, ocr_secondary,
      verification_status, suggestions, box, components (diseases with an X; certificate only),
      vaccine_check (does the name match the X marks; certificate only)
    """
    today = today or date.today()
    prepared = bs.prepare(path)                     # photo check + first reader + turning: done once
    layout, reasons = detect_layout(prepared["pieces"])
    if layout == "certificate":
        result = cr.read_certificate(path, today, verify_mode, prepared=prepared)
    else:
        result = bs.read_booklet(path, today, verify_mode=verify_mode, prepared=prepared)
        result.update(page_type=None, columns_found=False)
    for item in result["history"] + result["unclear"]:
        for k, v in ENTRY_DEFAULTS.items():
            item.setdefault(k, list(v) if isinstance(v, list) else v)
    if len(prepared["pieces"]) < bs.FEW_TEXT:
        layout = "unknown"                          # too little text to tell; the warnings ask for a new photo
    result["layout"], result["layout_reasons"] = layout, reasons
    return result


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    path, today = sys.argv[1], date.today()
    mode = next((a.split("=", 1)[1] for a in sys.argv if a.startswith("--verify=")), None)
    try:
        res = read(path, today, verify_mode=mode)
    except ImportError as exc:
        print(f"A package is missing ({exc}). Run:  python -m pip install rapidocr_onnxruntime opencv-python")
        return
    if "--json" in sys.argv:
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return
    sd = res["seconds_detail"]
    print(f"\n{path}: layout '{res['layout']}'" + (f" ({res['page_type']} page)" if res.get("page_type") else "")
          + f", {res['seconds']:.1f} s")
    print("  time per step: " + ", ".join(f"{k} {v:.2f} s" for k, v in sd.items()))
    if res["layout_reasons"]:
        print("  recognised by: " + ", ".join(res["layout_reasons"]))
    for w in res["photo_quality"]["warnings"]:
        print(f"  ! PHOTO: {w}")

    print("\nOK (passed all checks - pharmacist still glances over them):")
    for h in res["history"]:
        x = f"  X: {', '.join(h['components']) or '-'} [{h['vaccine_check']}]" if res["layout"] == "certificate" else ""
        flag = "  (please confirm)" if h["requires_manual_review"] else ""
        print(f"  {h['date']}  {h['vaccine'] or '-':<13} read as '{h['read_as']}', name '{h['name_read'] or '-'}'{x}{flag}")
        for note in h["notes"]:
            print(f"        ! {note}")
    print("\n?? Unclear (not used until the pharmacist checks):")
    for u in res["unclear"] or [{"read_as": "none", "vaccine": "", "reason": "", "suggestions": []}]:
        print(f"  '{u['read_as']}'  {u['vaccine'] or '-':<13} {u['reason']}")
        for s in u["suggestions"]:
            print(f"        suggestion: {date.fromisoformat(s['date']):%d.%m.%Y}  (from {s['from']})")
    if res["ignored"]:
        print("\nIgnored (not vaccinations):")
        for i in res["ignored"]:
            print(f"  '{i['text']}'  {i['reason']}")


if __name__ == "__main__":
    main()
