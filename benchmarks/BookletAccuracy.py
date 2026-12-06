"""How accurately the booklet reader and the rules handle the test booklets (Booklets/B1-B11, R1-R2).

Usage: python benchmarks/BookletAccuracy.py [--out benchmarks/booklet_accuracy.md]
Needs the OCR package (pip install rapidocr_onnxruntime), like UI/server.py.

Compares with benchmarks/booklet_truth.py (what the photos really contain, read by eye):
  1. Reading: every entry of every photo. An entry is
       correct    accepted by the reader with the right date and vaccine
       to check   shown to the pharmacist as unclear (no date taken over); 'suggested' = the right
                  date is among the reader's suggestions
       wrong      accepted with a wrong date or vaccine: the pharmacist must spot it (critical)
       missed     not found at all
  2. Status per vaccine, three ways, against the status from the true record:
       reader only            accepted entries only, nothing confirmed
       after confirmation     the pharmacist fills in the entries shown as unclear or missed, as written
                              in the booklet (with the brand)
                              (a wrong accepted entry stays, as nobody flagged it)
Reference date: 05.12.2026. Health questions are all answered 'no' (healthy person).
"""
import argparse
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in ("Core", "UI", "scanner", "benchmarks"):
    sys.path.insert(0, str(ROOT / folder))
sys.dont_write_bytecode = True

import vaccination_reader  # noqa: E402
import server  # noqa: E402
import VaccineTree as tree  # noqa: E402
from booklet_truth import BOOKLETS, PRODUCT, REFERENCE_DATE  # noqa: E402

ENTRY_QUESTIONS = (tree.ASK_HISTORY, tree.ASK_DATE, tree.ASK_PRODUCT)


def check(booklet, entries):
    """Engine answer for (date, dose type, brand) entries; every health question answered 'no'"""
    doses = {c: [] for c in server.COMPONENTS}
    for day, kind, brand in entries:
        for component in server.DOSE_TYPES.get(kind, []):
            doses[component].append((day, PRODUCT.get(brand)))
    groups = {}
    while True:
        result = tree.check_person(booklet["canton"], booklet["birth_date"], groups, doses,
                                   today=REFERENCE_DATE, allergies=booklet["allergies"])
        open_ = [q for q in result["questions"] if q not in ENTRY_QUESTIONS and q not in groups]
        if not open_:
            return {a["component"]: (a["status"], a["next_dose_date"]) for a in result["answers"]}
        groups.update({q: False for q in open_})


def read_photo(path, known):
    """[(date or None, dose type or None, sure, [suggested dates])] for one photo"""
    result = vaccination_reader.read(str(path), today=REFERENCE_DATE)
    found = []
    for sure, items in ((True, result["history"]), (False, result["unclear"])):
        for item in items:
            reason = item.get("reason") or ""
            if not sure and reason.startswith(server.NOT_A_DOSE):
                continue
            kind, brand = server.dose_type(item, known)
            kind = kind if kind in server.DOSE_TYPES else None
            suggestions = [s["date"] for s in item.get("suggestions") or []] + ([item["date"]] if item["date"] else [])
            day = date.fromisoformat(item["date"]) if item["date"] else None
            found.append({"date": day, "type": kind, "brand": brand, "sure": sure,
                          "suggested": {str(d) for d in suggestions}})
    return found


def compare(truth, found):
    """Sorts every true entry of one photo into correct / to check / wrong / missed"""
    rows, left = [], list(found)
    for day, kind, brand, _ in truth:
        match = next((f for f in left if f["sure"] and f["date"] == day and f["type"] == kind), None)
        if match is None:   # shown as unclear, right vaccine
            match = next((f for f in left if not f["sure"] and f["type"] == kind
                          and (str(day) in f["suggested"] or f["date"] in (day, None))), None)
        if match is None:   # unclear with another vaccine, or accepted wrongly, same date
            match = next((f for f in left if f["date"] == day or str(day) in f["suggested"]), None)
        if match is None:
            rows.append((day, kind, "missed", None))
            continue
        left.remove(match)
        if match["sure"]:
            outcome = "correct" if (match["date"], match["type"]) == (day, kind) else "wrong"
        else:
            outcome = "to check"
        rows.append((day, kind, outcome, match))
    extra = [f for f in left if f["sure"]]   # accepted, but not in the record: wrong as well
    return rows, extra


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(ROOT / "benchmarks" / "booklet_accuracy.md"))
    args = parser.parse_args()
    known = server.brands()
    lines = [f"# Booklet reader accuracy ({len(BOOKLETS)} fictional test booklets)", "",
             f"Reference date {REFERENCE_DATE:%d.%m.%Y}. Made by `python benchmarks/BookletAccuracy.py`. "
             "True content: `benchmarks/booklet_truth.py` (read by eye from the photos).", "",
             "## 1. Reading the entries", "",
             "| Booklet | Photo | Entries | Correct | To check (right date suggested) | Wrong | Missed | Seconds |",
             "|---|---|---|---|---|---|---|---|"]
    totals, problems, statuses = Counter(), [], []
    for key, booklet in BOOKLETS.items():
        accepted, confirmed = [], []
        for photo in sorted({e[3] for e in booklet["entries"]}):
            truth = [e for e in booklet["entries"] if e[3] == photo]
            start = time.time()
            found = read_photo(ROOT / "Booklets" / photo, known)
            seconds = time.time() - start
            rows, extra = compare(truth, found)
            count = Counter(outcome for *_, outcome, _ in rows)
            suggested = sum(1 for day, _, outcome, f in rows if outcome == "to check" and str(day) in f["suggested"])
            count["wrong"] += len(extra)
            totals.update(count)
            totals["entries"] += len(truth)
            totals["suggested"] += suggested
            totals["seconds"] += seconds
            lines.append(f"| {key} | {photo} | {len(truth)} | {count['correct']} | {count['to check']} ({suggested}) "
                         f"| {count['wrong']} | {count['missed']} | {seconds:.1f} |")
            for (day, kind, outcome, f), (*_, brand, _) in zip(rows, truth):
                if outcome in ("wrong", "missed"):
                    problems.append(f"{key} {photo}: {day or 'year only'} {kind or 'other vaccine'}: {outcome}"
                                    + (f" (read {f['date']} {f['type']})" if f else ""))
                # What the form holds: accepted entries as read; the rest as the pharmacist confirms it
                if outcome in ("correct", "wrong"):
                    accepted.append((f["date"], f["type"], f["brand"]))
                    confirmed.append((f["date"], f["type"], f["brand"]))
                else:
                    confirmed.append((day, kind, brand))
            for f in extra:
                problems.append(f"{key} {photo}: accepted {f['date']} {f['type']}, not in the record")
                accepted.append((f["date"], f["type"], f["brand"]))
                confirmed.append((f["date"], f["type"], f["brand"]))
        truth_entries = [(d, k, b) for d, k, b, _ in booklet["entries"]]
        expected = check(booklet, truth_entries)
        statuses.append((key, booklet, expected, check(booklet, accepted), check(booklet, confirmed)))
    lines += [f"| **All** | | {totals['entries']} | {totals['correct']} | {totals['to check']} ({totals['suggested']}) "
              f"| {totals['wrong']} | {totals['missed']} | {totals['seconds']:.1f} |", ""]
    lines += ["Wrong or missed entries:", ""] + [f"- {p}" for p in problems or ["none"]] + [""]

    lines += ["## 2. Status per vaccine", "",
              "Same status and next date as with the true record. 'Reader only': accepted entries, nothing confirmed. "
              "'After confirmation': the pharmacist filled in the entries shown as unclear.", "",
              "| Booklet | Vaccines | Reader only | After confirmation |", "|---|---|---|---|"]
    same_total = Counter()
    for key, booklet, expected, reader, confirmed in statuses:
        same_reader = sum(reader[c] == v for c, v in expected.items())
        same_confirmed = sum(confirmed[c] == v for c, v in expected.items())
        same_total.update(all=len(expected), reader=same_reader, confirmed=same_confirmed)
        lines.append(f"| {key} {booklet['name']} ({booklet['canton']}) | {len(expected)} | {same_reader} | {same_confirmed} |")
    lines += [f"| **All** | {same_total['all']} | {same_total['reader']} | {same_total['confirmed']} |", ""]
    lines += ["### Status from the true record", "", "| Booklet | Vaccine | Status | Next dose |", "|---|---|---|---|"]
    for key, booklet, expected, *_ in statuses:
        for component, (status, due) in expected.items():
            lines.append(f"| {key} | {component} | {status} | {due:%d.%m.%Y} |" if due else
                         f"| {key} | {component} | {status} | |")
    text = "\n".join(lines) + "\n"
    Path(args.out).write_text(text, encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
