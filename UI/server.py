"""Counter Assistant in the browser.

Usage: python UI/server.py [port]

Reachable from other devices in the local network (the address is printed at start).
Nothing is stored or logged.

Reading photos of a vaccination record uses OCR on this computer (scanner/),
nothing is sent anywhere. It needs: pip install rapidocr_onnxruntime

The chat assistant (UI/chat.py) is off unless an OpenAI-compatible API is set with LLM_BASE_URL,
LLM_API_KEY and LLM_MODEL. When on, the questions typed into it are sent to that API, and the details of
the person in the form only when the pharmacist ticks "Share this person's details".
"""
import base64
import csv
import io
import json
import os
import re
import sys
import threading
import webbrowser
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
# BAG Spezialitätenliste prices, product data only. VACCINE_PRICES_FILE: another file (tests)
PRICES = Path(os.environ.get("VACCINE_PRICES_FILE") or HERE / "vaccine-prices.json")
sys.path.insert(0, str(HERE.parent / "Core"))
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / "scanner"))

import VaccineTree as tree  # noqa: E402
import RiskQuestionnaire  # noqa: E402
from QueryDatabase import ingredients, query  # noqa: E402
from patient_explainer import explain, info_sheet, info_to_html, to_html  # noqa: E402
import booklet_scanner as scanner  # noqa: E402
import vaccination_reader  # noqa: E402
from brand_names import EXTRA_BRANDS, find_brand_name, simple  # noqa: E402
import chat  # noqa: E402

COMPONENTS = [row["component"] for row in
              query("SELECT DISTINCT component FROM schedule_rules ORDER BY component")]

# What can be picked as an earlier dose -> components it counts for
DOSE_TYPES = {
    "Diphtheria-tetanus (dT)": ["Diphtheria-tetanus"],
    "Diphtheria-tetanus-pertussis (dTpa)": ["Diphtheria-tetanus", "Pertussis"],
    "Diphtheria-tetanus-polio (dT-IPV)": ["Diphtheria-tetanus", "Poliomyelitis"],
    "Diphtheria-tetanus-pertussis-polio (dTpa-IPV)": ["Diphtheria-tetanus", "Pertussis", "Poliomyelitis"],
    **{name: [name] for name in COMPONENTS if name != "Diphtheria-tetanus"},
}

# Their texts do not explain who belongs to the group
NO_HELP = ("Pregnant", "Regular contact with infants under 6 months")


# English text -> {"de": ..., "fr": ..., "en": ..., "it": ...}. Read on every page load, so edits show up
def translations():
    with (HERE / "translations.csv").open(encoding="utf-8-sig", newline="") as file:
        return {row.pop("text"): row for row in csv.DictReader(file)}


# Explains the groups, e.g. which chronic conditions count
def group_help():
    texts = {}
    for sql in (
        """SELECT risk_group, applies_to AS text FROM coverage_rules
           WHERE vaccine_id IS NOT NULL AND (max_age IS NULL OR max_age >= 16)""",
        "SELECT risk_group, passage AS text FROM schedule_rules",
    ):
        found = {}
        for row in query(sql):
            if row["risk_group"]:
                found.setdefault(row["risk_group"], {})[row["text"]] = True   # no duplicates
        for group, lines in found.items():
            texts.setdefault(group, list(lines))
    for row in query("SELECT trigger_condition, passage FROM doctor_order_rules"):
        if row["trigger_condition"] in tree.DOCTOR_GROUPS:
            texts[tree.DOCTOR_GROUPS[row["trigger_condition"]]] = [row["passage"]]
    return {group: lines for group, lines in texts.items() if group not in NO_HELP}


def setup():
    return {
        "cantons": [dict(row) for row in
                    query("SELECT code, name, general_conditions FROM cantons ORDER BY name")],
        "vaccines": [row["name"] for row in query("SELECT name FROM vaccines ORDER BY id")],
        "dose_types": list(DOSE_TYPES),
        "dose_components": DOSE_TYPES,
        "products": tree.PRODUCTS,
        # Brand -> product type that changes the schedule (e.g. Prevenar 20 -> PCV20)
        "schedule_product": SCHEDULE_PRODUCT,
        "part_of": tree.PART_OF,
        "canton_groups": list(tree.CANTON_GROUPS.values()),
        "entry_questions": [tree.ASK_HISTORY, tree.ASK_DATE, tree.ASK_PRODUCT],
        # Ingredients a person can be allergic to (Unisanté composition table)
        "allergies": [{"code": row["code"], "name": row["name_en"]} for row in ingredients()],
        "help": group_help(),
        "texts": translations(),
        "chat": chat.ENABLED,
        # The page checks a question with these before sending it: personal details are never sent
        "privacy": [{"kind": kind, "pattern": pattern, "ignore_case": ignore_case}
                    for kind, pattern, ignore_case in chat.PRIVACY],
        "names": chat.NAMES,
        # Health questionnaire from Data/vaccinationrecommendation.md (read on every page load)
        "risk_questionnaire": RiskQuestionnaire.questionnaire(),
    }


def check(data):
    birth_date = date.fromisoformat(data["birth_date"])
    if birth_date > date.today():
        raise ValueError("The date of birth is in the future")
    # With a record, a vaccine that is not in it was not given
    doses = {name: [] if data["has_record"] else None for name in COMPONENTS}
    if data["has_record"]:
        for dose in data["doses"]:
            if not dose["type"]:
                raise ValueError("Choose the vaccine of every earlier dose")
            day =date.fromisoformat(dose["date"]) if dose["date"] else None
            for component in DOSE_TYPES[dose["type"]]:
                doses[component].append((day, dose["product"] or None))
    # None = allergies not asked, [] = none
    result = tree.check_person(data["canton"], birth_date, data["groups"], doses, data["vaccines"],
                               allergies=data.get("allergies"))
    if result is None:
        raise ValueError("Unknown canton")
    return result


# Health questionnaire: data = RiskQuestionnaire.recommend's answers. Preliminary, for the pharmacist to confirm
def risk_check(data):
    return RiskQuestionnaire.recommend(data)


# --- Reading pictures of a vaccination record with OCR (scanner/, offline) ---
# Brand -> product as the schedule rules name it (tree.PRODUCTS). Capvaxive is not in the database
SCHEDULE_PRODUCT = {
    "Prevenar 13": "PCV13", "Vaxneuvance": "PCV15", "Prevenar 20": "PCV20", "Capvaxive": "PCV21",
    "Pneumovax 23 polysaccharidique (PPV)": "PPV23",
    "Shingrix": "Adjuvanted subunit vaccine", "Zostavax": "Live zoster vaccine",
}


# Combinations for children (with Hib and/or hepatitis B) have no product_components on purpose: they are
# never offered for adults. A dose in a childhood record still counts for these components
CHILD_COMBINATIONS = {"DTPa-HepB-IPV+Hib": ["Diphtheria-tetanus", "Pertussis", "Poliomyelitis"],
                      "DTPa-IPV+Hib": ["Diphtheria-tetanus", "Pertussis", "Poliomyelitis"]}


# Brand -> components it counts for, from the database and brand_names.EXTRA_BRANDS
def brands():
    found = {}
    for row in query("""SELECT n.name, pc.component, p.disease_fr FROM product_names n
                        JOIN products p ON p.id = n.product_id
                        LEFT JOIN product_components pc ON pc.product_id = n.product_id"""):
        found.setdefault(row["name"], set(CHILD_COMBINATIONS.get(row["disease_fr"], [])))
        if row["component"]:
            found[row["name"]].add(row["component"])
    for brand, kind in EXTRA_BRANDS.items():
        found.setdefault(brand, set(DOSE_TYPES[kind]))
    return found


# Vaccine group of the scanner -> dose type of the form. "other" only counts through its brand
DT, DTPA = "Diphtheria-tetanus (dT)", "Diphtheria-tetanus-pertussis (dTpa)"
SCANNER_GROUPS = {"tbe": "TBE (FSME)", "dt": DT, "influenza": "Influenza", "covid19": "COVID-19",
                  "zoster": "Herpes zoster (shingles)", "pneumococcal": "Pneumococcal", "rsv": "RSV"}
# Names the scanner knows in its "dt" group that include pertussis. A dT page heading alone does not
PERTUSSIS_NAMES = {"dtpa", "dtap", "tdap", "dtp", "dtpa-ipv", "ditepe", "ditepen", "diteper", "bitepe",
                   "bitepen", "biteper", "tepen", "teper"}
WITH_POLIO = {DT: "Diphtheria-tetanus-polio (dT-IPV)", DTPA: "Diphtheria-tetanus-pertussis-polio (dTpa-IPV)"}
POLIO = "Poliomyelitis"
# Meningococcal entries the scanner puts under 'other' when no brand is read, e.g. 'Méningocoques ACWY'
MENINGOCOCCAL = ((re.compile(r"acwy|menveo|nimenrix|mencevax|menquadfi"), "Meningococci A, C, W, Y"),
                 (re.compile(r"meningo(coques|kokken|cocci)b|bexsero|trumenba"), "Meningococci B"))
# Unclear entries that are not a dose at all
NOT_A_DOSE = ("note (next", "duplicate", "date in the future")


def dose_type(item, known):
    """(dose type or None, brand or None) of one entry the scanner read"""
    brand = find_brand_name(item["name_read"], known)[0] if item["name_read"] else None
    marked = item.get("components") or []   # X marks, certificate layout only
    if brand and known[brand] and marked:
        # More is marked than this brand contains ('Boostrix Polio' read as 'Boostrix'): the marks count
        missing = ("polio" in marked and "Poliomyelitis" not in known[brand]) \
            or ("pertussis" in marked and "Pertussis" not in known[brand])
        if missing:
            brand = None
    if brand and known[brand]:
        kind = next((name for name, parts in DOSE_TYPES.items() if set(parts) == known[brand]), None)
        if kind:
            return kind, brand
    text = simple(item["name_read"] or item.get("name") or "")
    if item["vaccine"] == "other":
        for pattern, component in MENINGOCOCCAL:
            if pattern.search(text):
                return component, brand
        if item.get("name") in scanner.WEAK:   # only 'Polio' or 'IPV', not on the diphtheria-tetanus page
            return POLIO, brand
    kind = SCANNER_GROUPS.get(item["vaccine"])
    if kind == DT and item.get("components"):          # the X marks of the BAG form
        pertussis = "pertussis" in item["components"] or item.get("name") in PERTUSSIS_NAMES
        polio = "polio" in item["components"] or bool(re.search(r"polio|ipv", text))
        kind = DTPA if pertussis else DT
        return (WITH_POLIO[kind] if polio else kind), brand
    if kind == DT and item.get("name") in PERTUSSIS_NAMES:
        kind = DTPA
    if kind in WITH_POLIO and re.search(r"polio|ipv", text):   # e.g. 'DiTePer + Polio', 'DTPa-IPV'
        kind = WITH_POLIO[kind]
    return kind, brand


def doses_from_booklet(result, known):
    """The scanner's result (vaccination_reader.read) as the form needs it. An entry the
    scanner is unsure about becomes a dose without a date, for the pharmacist to fill in: the
    scanner's readings are only shown as suggestions, never taken over"""
    doses, skipped = [], []
    for item, sure in [(i, True) for i in result["history"]] + [(i, False) for i in result["unclear"]]:
        kind, brand = dose_type(item, known)
        label = brand or item["name_read"] or item["vaccine"]
        maybe = [f"maybe {date.fromisoformat(s['date']):%d.%m.%Y} ({s['from']})" for s in item.get("suggestions", [])]
        reason = item.get("reason") or ""
        if not sure and reason.startswith(NOT_A_DOSE):
            skipped.append({"brand": label, "date": item["date"], "reason": reason})
            continue
        if not sure and reason == scanner.NO_NAME and not kind:
            # The date was read well, the vaccine was not: it stays empty for the pharmacist to choose
            doses.append({"type": "", "date": item["date"], "brand": item["name_read"], "product": None,
                          "note": "Vaccine name not readable, please choose the vaccine"})
            continue
        if kind not in DOSE_TYPES:
            why = "Not needed for these checks" if item["vaccine"] == "other" or brand else "Not recognised"
            skipped.append({"brand": label, "date": item["date"] if sure else None,
                            "reason": why if sure else "; ".join([f"{why}: {reason}"] + maybe)})
            continue
        notes = list(item["notes"]) if sure else [reason] + maybe
        doses.append({"type": kind, "date": item["date"] if sure else None, "brand": label,
                      "product": SCHEDULE_PRODUCT.get(brand), "note": "; ".join(notes)})
    return {"doses": doses, "skipped": skipped, "warnings": result["photo_quality"]["warnings"]}


# The scanner keeps one shared OCR engine. Photos read at the same time only slow each other down
# (3 photos at once took about 68 s instead of about 35 s one after another), so read one at a time
SCAN_LOCK = threading.Lock()


# data["image"]: one picture as a data URL. Returns the doses as the form needs them, what was
# read but cannot be added (not a vaccine the rules know, or not a dose), and warnings about the photo
def scan(data):
    from PIL import Image

    image = str(data["image"])
    if not image.startswith("data:image/"):
        raise ValueError("Not a picture")
    try:
        photo = io.BytesIO(base64.b64decode(image.split(",", 1)[1]))
        Image.open(photo).verify()
        photo.seek(0)
    except Exception as error:
        raise ValueError("Not a picture") from error
    try:
        with SCAN_LOCK:
            result = vaccination_reader.read(photo)
    except ImportError as error:
        raise ValueError("Reading photos needs the OCR package. Install it with: "
                         "pip install rapidocr_onnxruntime opencv-python") from error
    return doses_from_booklet(result, brands())


# Optional add-on, only when the pharmacist chooses vaccination-record scanning (scanner/record_scan.py).
# /api/scan above is not changed by it. data["image"]: one picture of an official certificate page as a
# data URL. Returns {"vaccination_record_scan": {...}}: the table read cell by cell, for review
def scan_record(data):
    from PIL import Image

    image = str(data["image"])
    if not image.startswith("data:image/"):
        raise ValueError("Not a picture")
    try:
        photo = io.BytesIO(base64.b64decode(image.split(",", 1)[1]))
        Image.open(photo).verify()
        photo.seek(0)
    except Exception as error:
        raise ValueError("Not a picture") from error
    try:
        import record_scan
        with SCAN_LOCK:
            return record_scan.scan_record(photo)
    except ImportError as error:
        raise ValueError("Vaccination-record scanning needs the OCR packages. Install them with: "
                         "pip install rapidocr_onnxruntime opencv-python") from error


# Printable patient handout, one page per language. data["patient"] = check()["patient"]
# data["estimate"] (optional): estimated price of today's vaccinations (not an invoice), see
# patient_explainer/estimate.py
# data["pharmacist"] (required): name of the advising pharmacist, printed at the signature
# data["pharmacy"] (required): name of the pharmacy, printed at the top
def printed_fields(data):
    """Languages and the names printed on the handout and the information sheet."""
    langs = list(dict.fromkeys(data["langs"]))   # no language twice
    if not langs:
        raise ValueError("Choose a language for the handout")
    pharmacist = data.get("pharmacist")
    if not isinstance(pharmacist, str) or not pharmacist.strip():
        raise ValueError("Enter your name. It is printed on the handout.")
    pharmacy = data.get("pharmacy")
    if not isinstance(pharmacy, str) or not pharmacy.strip():
        raise ValueError("Enter the name of the pharmacy. It is printed on the handout.")
    return langs, {"pharmacist": pharmacist, "pharmacy": pharmacy,
                   "patient_name": data.get("patient_name"), "birth_date": data.get("birth_date")}


def handout(data):
    langs, names = printed_fields(data)
    explanations = [explain(data["patient"], lang, estimate=data.get("estimate"), **names)
                    for lang in langs]
    return {"html": to_html(*explanations), "warnings": explanations[0].warnings}


# Information sheet for the vaccinations that are possible here but were not given today:
# the disease, its possible consequences, side effects, what to tell before and do after a
# vaccination, and what declining means. Same fields as the handout, without the estimate
def information_sheet(data):
    langs, names = printed_fields(data)
    sheets = [info_sheet(data["patient"], lang, **names) for lang in langs]
    if sheets[0] is None:
        raise ValueError("There is no vaccination that is possible here and was not given today.")
    return {"html": info_to_html(*sheets), "warnings": sheets[0].warnings}


# data["messages"]: [{"role": "user" or "assistant", "content": text}], the last one the question.
# data["person"] (optional): the same data as /api/check, only when the pharmacist shares it
# data["context"] (optional): {"vaccine", "products"} the answer before returned, so follow-ups need not repeat
# them. The page drops it with a new person
def ask(data, on_text=None, on_event=None):
    if not chat.ENABLED:
        raise ValueError("The assistant is off. Set LLM_API_KEY (and LLM_BASE_URL, LLM_MODEL) and restart.")
    return ASSISTANT.reply(data["messages"], data.get("language", "en"), data.get("person") or None, on_text,
                           on_event, context=data.get("context") or None)


ASSISTANT = chat.Assistant(check, DOSE_TYPES)


class Handler(BaseHTTPRequestHandler):
    def send(self, status, body, content_type="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, default=str).encode()   # default=str: dates
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # The chat answer as one JSON object per line: {"privacy": "shared"} if the question is sent with
    # the form's person (as placeholders), {"status": tool} while looking up, {"partial": text so far} while the
    # model writes, then {"done": answer} or {"error": message}. No Content-Length: closing the connection ends it
    def send_chat(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def line(value):
            self.wfile.write(json.dumps(value, default=str).encode() + b"\n")
            self.wfile.flush()

        try:
            try:
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                line({"done": ask(data, lambda text: line({"partial": text}), line)})
            except (ValueError, KeyError, TypeError) as error:
                line({"error": str(error)})
        except ConnectionError:
            pass   # the page was closed

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            self.send(200, (HERE / "index.html").read_bytes(), "text/html")
        elif path == "/api/setup":
            self.send(200, setup())
        elif path == "/vaccine-prices.json":   # written by the monthly job: python -m bag_prices run
            if PRICES.exists():
                self.send(200, PRICES.read_bytes(), "application/json")
            else:
                self.send(404, {"error": "No price file yet. Run: python -m bag_prices run"})
        else:
            self.send(404, {"error": "Not found"})

    def do_POST(self):
        if self.path == "/api/chat":
            return self.send_chat()
        actions = {"/api/check": check, "/api/handout": handout, "/api/info-sheet": information_sheet,
                   "/api/scan": scan, "/api/scan-record": scan_record, "/api/risk-check": risk_check}
        if self.path not in actions:
            return self.send(404, {"error": "Not found"})
        try:
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send(200, actions[self.path](data))
        except (ValueError, KeyError, TypeError) as error:
            self.send(400, {"error": str(error)})

    def log_message(self, *args):
        pass   # no logs


def local_ip():
    """This computer's address in the local network (no packet is sent)."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"Open http://127.0.0.1:{port}  (stop with Ctrl+C)")
    print(f"On the local network: http://{local_ip()}:{port}")
    webbrowser.open(f"http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
