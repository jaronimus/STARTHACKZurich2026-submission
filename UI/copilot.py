"""Copilot: clinical decision support for one vaccination of the person in the form.

Three tools for the chat (UI/chat.py), each deterministic: code decides, the language model only phrases.

  assess(person, vaccine, check)       Is this person eligible? Four classes (see CLASSES), kept apart from
                                       the vaccination recommendation (rule engine status), the pharmacy
                                       permission (canton) and the insurance (KLV).
  compare(person, vaccine, check)      The products of the vaccine: suitable, to verify, unsuitable, with
                                       the reasons, and the differences that matter for this person.
  reimbursement(person, names, ...)    The BAG Spezialitätenliste entry of each product: price, pack,
                                       status, limitations (checked against the person where a rule
                                       exists), validity dates, official link.

Sources, each used for one purpose only:
  rule engine (Core/VaccineTree.py)      due or not, pharmacy permission, KLV insurance, open questions
  allergy database (products/ingredients) composition, allergens, live or not      (Databases/vaccines.db)
  Data/product_information.json           product characteristics, quoted from official BAG documents
  UI/vaccine-prices.json                  SL prices and reimbursement (monthly job: python -m bag_prices run)

Nothing is made up: a fact that no source states is reported as "not stated", and a missing allergen
entry is never read as "free of it". Only product data is fetched from outside (the SL release check of
SLSync); nothing about the person leaves this computer through these tools.
"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRODUCT_INFO = ROOT / "Data" / "product_information.json"
PRICES = Path(os.environ.get("VACCINE_PRICES_FILE") or ROOT / "UI" / "vaccine-prices.json")
SL_SEARCH = "https://sl.bag.admin.ch/sl?search={}&page=1&size=25"
STALE_DAYS = 45            # as the price list in the page: an older SL file is flagged

# Vaccine (database name) -> price group in vaccine-prices.json (bag_prices/mapping.py)
PRICE_GROUP = {"Influenza": "influenza", "COVID-19": "covid19", "TBE (FSME)": "tbe",
               "Herpes zoster (shingles)": "shingles", "Pneumococcal": "pneumococcal",
               "Meningococci A, C, W, Y": "menacwy", "Meningococci B": "menb", "RSV": "rsv"}

ELIGIBLE, PRECAUTIONS = "ELIGIBLE", "ELIGIBLE_WITH_PRECAUTIONS"
CONTRAINDICATED, INSUFFICIENT = "CONTRAINDICATED", "INSUFFICIENT_INFORMATION"
CLASSES = {ELIGIBLE: "Eligible based on available information",
           PRECAUTIONS: "Eligible with precautions",
           CONTRAINDICATED: "Contraindicated",
           INSUFFICIENT: "Insufficient information"}
SUITABLE, VERIFY, UNSUITABLE = "suitable", "verify", "unsuitable"

LIVE_EXCLUDED_BY = ("Pregnant", "Pregnant or gave birth in the last 4 weeks", "Immunodeficiency",
                    "Severe immunodeficiency")
GENERAL_LIMITATION = "0808-NEU"   # the SL text that applies to every vaccine (KLV Art. 12a, maximum prices)

# Asked before every vaccination; the app does not record them
ALWAYS_VERIFY = ["Previous reactions to a vaccine (e.g. anaphylaxis) and to its components: not recorded "
                 "in the app, ask the person.",
                 "Acute illness with fever today: not recorded in the app, ask the person.",
                 "Professional verification of the product information (www.swissmedicinfo.ch) before "
                 "administration."]

FACT_LABELS = {"technology": "Vaccine technology", "dose_class": "Dose", "antigen_amount": "Antigen amount",
               "min_age_months": "Approved from", "route": "Administration", "valency": "Valency",
               "adjuvanted": "Adjuvant", "schedule": "Schedule", "availability": "Availability",
               "indication_note": "Approved indication"}


def _today():
    return date.today()


class JsonFile:
    """A JSON file read again only when it changed (the monthly job replaces it while the server runs)"""

    def __init__(self, path, index=None):
        self.path, self.index, self.stamp, self.value = Path(path), index, None, None
        self.lock = threading.Lock()

    def get(self):
        try:
            stamp = self.path.stat().st_mtime_ns
        except FileNotFoundError:
            return None
        with self.lock:
            if stamp != self.stamp:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                self.value = self.index(data) if self.index else data
                self.stamp = stamp
            return self.value


def _index_prices(data):
    """Price group -> packs, and an index lower-case first word of the name -> packs (fast lookups)"""
    by_word = {}
    for group, packs in data.get("vaccines", {}).items():
        for pack in packs:
            word = re.split(r"[\s®]+", pack["name"].strip().lower())[0]
            by_word.setdefault(word, []).append({**pack, "group": group})
    return {"data": data, "by_word": by_word}


def _index_products(data):
    data["by_key"] = {p["key"]: p for p in data["products"]}
    return data


PRODUCTS = JsonFile(PRODUCT_INFO, _index_products)
SL = JsonFile(PRICES, _index_prices)


# --- Synchronisation with the BAG Spezialitätenliste ----------------------------------------------

class SLSync:
    """Is the local SL file the current release? Asks BAG's resources API (what its own download page
    uses) at most every CHECK_EVERY seconds, in the background, and when a newer release is out, runs
    the monthly job (python -m bag_prices run) once in a background thread, with all its safety checks.
    Only product data: the request carries nothing about any person.
    Off with SL_AUTO_SYNC=0 (tests, offline use): then only the local file's date is reported."""

    CHECK_EVERY = 6 * 3600

    def __init__(self, enabled=None):
        self.enabled = os.environ.get("SL_AUTO_SYNC", "1") != "0" if enabled is None else enabled
        self.current, self.checked, self.error, self.syncing = None, 0.0, None, False
        self.lock = threading.Lock()

    def _check(self):
        try:
            from bag_prices import job
            cfg = job.load_config()
            _, release = job.resolve_current(cfg)
            with self.lock:
                self.current, self.error = release, None
            local = (SL.get() or {}).get("data", {}).get("releaseDate")
            if local is None or release > local:
                self._sync(job, cfg)
        except Exception as error:   # no network, BAG down: the local file stays, and the answer says so
            with self.lock:
                self.error = f"Could not reach the BAG SL service: {str(error)[:120]}"

    def _sync(self, job, cfg):
        with self.lock:
            if self.syncing:
                return
            self.syncing = True
        try:
            job.run(cfg, log=lambda text: None)
        finally:
            with self.lock:
                self.syncing = False

    def poke(self):
        """Starts a check in the background if one is due; never waits for the network"""
        if not self.enabled:
            return
        with self.lock:
            if time.time() - self.checked < self.CHECK_EVERY:
                return
            self.checked = time.time()
        threading.Thread(target=self._check, daemon=True).start()

    def status(self, today=None):
        self.poke()
        data = (SL.get() or {}).get("data") or {}
        release = data.get("releaseDate")
        today = today or _today()
        age = (today - date.fromisoformat(release)).days if release else None
        with self.lock:
            current, error, syncing = self.current, self.error, self.syncing
        state = {"title": "BAG Spezialitätenliste", "version": f"release {release}" if release else "missing",
                 "url": "https://sl.bag.admin.ch/sl",
                 "source": "BAG Spezialitätenliste (FHIR export, official download)",
                 "release": release, "retrieved": (data.get("downloadedAt") or "")[:10] or None,
                 "official_search": "https://sl.bag.admin.ch/sl"}
        warnings = []
        if not release:
            warnings.append("No SL file on this computer: run python -m bag_prices run")
        elif current and current > release:
            warnings.append(f"A newer SL release ({current}) exists; this answer uses {release}."
                            + (" The update is running." if syncing else ""))
        elif age is not None and age > STALE_DAYS:
            warnings.append(f"The SL file is {age} days old (release {release}): prices may be outdated.")
        if error and not current:
            warnings.append("Could not check for a newer SL release (offline?): using the local file.")
        state["current_release_checked"] = current
        state["warnings"] = warnings
        return state


SYNC = SLSync()


# --- The person -----------------------------------------------------------------------------------

def age_months(person, today=None):
    if not person or not person.get("birth_date"):
        return None
    birth, today = date.fromisoformat(person["birth_date"]), today or _today()
    return (today.year - birth.year) * 12 + today.month - birth.month - (today.day < birth.day)


def condition(rule, person, today=None):
    """True, False or None (not known) for {"min_age": years, "any_group": [...]} or {"any": [rules]}"""
    if "any" in rule:
        results = [condition(r, person, today) for r in rule["any"]]
        return True if True in results else (None if None in results else False)
    months = age_months(person, today)
    if months is None:
        return None
    if months < rule.get("min_age", 0) * 12:
        return False
    if not rule.get("any_group"):
        return True
    groups = (person or {}).get("groups") or {}
    answers = [groups.get(g) for g in rule["any_group"]]
    return True if True in answers else (None if None in answers else False)


def _unanswered(rule, person):
    """Risk groups of a rule the form has not answered yet"""
    groups = (person or {}).get("groups") or {}
    found = []
    for part in rule.get("any", [rule]):
        found += [g for g in part.get("any_group", []) if g not in groups and g not in found]
    return found


def _allergy_names():
    from Core import QueryDatabase
    return {row["code"]: row["name_en"] for row in QueryDatabase.ingredients()}


# --- Products -------------------------------------------------------------------------------------

def _info():
    info = PRODUCTS.get()
    if info is None:
        raise ValueError(f"Missing {PRODUCT_INFO.name}")
    return info


def _source(source_id):
    source = _info()["sources"].get(source_id) or {}
    return {"id": source_id, "title": source.get("title"), "version": source.get("version"),
            "url": source.get("url")}


def _sl_packs(prefix, group=None):
    index = SL.get()
    if not index or not prefix:
        return []
    word = prefix.strip().lower().split()[0]
    return [p for p in index["by_word"].get(word, []) if p["name"].lower().startswith(prefix.lower())
            and (group is None or p["group"] == group)]


def _composition(component):
    """Allergy database: product name -> {manufacturer, vaccine_type, ingredients, source}"""
    from Core import QueryDatabase
    found = {}
    for product in QueryDatabase.products_for_component(component):
        for name in product["names"]:
            found[name] = product
    return found


def catalogue(vaccine):
    """Every product of a vaccine: those with verified product information, then SL products without it,
    then allergy-database products found in neither (no longer listed?)"""
    info = _info()
    group = PRICE_GROUP.get(vaccine)
    entries = [dict(p) for p in info["products"] if p["vaccine"] == vaccine]
    covered_sl = {pack["gtin"] or pack["name"] for p in entries for pack in _sl_packs(p["sl_name_prefix"], group)}
    index = SL.get()
    if index and group:
        seen = set()
        for pack in index["data"]["vaccines"].get(group, []):
            if (pack["gtin"] or pack["name"]) in covered_sl:
                continue
            brand = re.split(r"[\s®]+", pack["name"].strip())[0]
            if brand.lower() in seen:
                continue
            seen.add(brand.lower())
            entries.append({"key": brand.lower(), "brand": brand, "vaccine": vaccine, "unisante_names": [],
                            "unisante_formulation": None, "sl_name_prefix": brand, "facts": {},
                            "unverified": "On the SL, but no verified product information in the Copilot's "
                                          "sources: check the product information."})
    components = {p.get("component") for p in entries if p.get("component")} or {vaccine}
    linked = {name for p in entries for name in p.get("unisante_names", [])}
    for component in components:
        try:
            composition = _composition(component)
        except Exception:
            composition = {}
        for name, product in composition.items():
            if name in linked or any(name in p.get("unisante_names", []) for p in entries):
                continue
            entries.append({"key": name.lower(), "brand": name, "vaccine": vaccine, "component": component,
                            "unisante_names": [name], "unisante_formulation": f"{name} (Unisanté composition table)",
                            "sl_name_prefix": None, "facts": {},
                            "unverified": "In the allergy database only: not in the BAG list of products and "
                                          "not on the current SL. Check whether it is still available."})
            linked.add(name)
    return entries


def resolve_products(names, vaccine=None):
    """Product names as the pharmacist or the model writes them -> catalogue entries"""
    vaccines = [vaccine] if vaccine else list(dict.fromkeys(p["vaccine"] for p in _info()["products"]))
    pool = [entry for v in vaccines for entry in catalogue(v)]
    found = []
    for name in names:
        text = re.sub(r"[®™]", "", str(name)).strip().casefold()
        match = [e for e in pool if text in (e["key"], e["brand"].casefold())
                 or any(text == n.casefold() for n in e.get("unisante_names", []))]
        if not match and text:   # "Efluelda TIV 2026/2027", "Fluarix Tetra": the brand is the first word
            match = [e for e in pool if e["brand"].casefold().startswith(text.split()[0])]
        if not match:
            raise ValueError(f"Unknown product {name!r}. Known: {sorted({e['brand'] for e in pool})}")
        if match[0] not in found:
            found.append(match[0])
    return found


def _facts(entry):
    out = {}
    for key, fact in entry.get("facts", {}).items():
        value = fact["value"]
        if key == "min_age_months":
            value = f"{value // 12} years" if value >= 12 and value % 12 == 0 else f"{value} months"
        elif key == "adjuvanted":
            value = "adjuvanted" if value else "not adjuvanted"
        out[key] = {"label": FACT_LABELS.get(key, key), "value": value, "source": fact["source"],
                    "quote": fact.get("quote")}
    return out


def product_row(entry, person, today=None, composition=None):
    """One product checked against the person. person None: only the facts, nothing decided"""
    facts = _facts(entry)
    not_stated = [FACT_LABELS[k] for k in ("technology", "dose_class", "min_age_months", "adjuvanted", "route",
                                           "valency", "antigen_amount") if k not in facts]
    names = entry.get("unisante_names") or []
    product = next((composition[n] for n in names if composition and n in composition), None)
    allergies = (person or {}).get("allergies") if person else None
    groups = (person or {}).get("groups") or {}
    row = {"key": entry["key"], "product": entry["brand"], "vaccine": entry["vaccine"], "facts": facts,
           "not_stated": not_stated, "unverified": entry.get("unverified"),
           "manufacturer": None, "composition": None, "composition_source": None, "live": None,
           "allergens_found": [], "suitability": None, "reasons": [], "notes": [], "sources": []}
    sl = _sl_packs(entry.get("sl_name_prefix"), PRICE_GROUP.get(entry["vaccine"]))
    row["sl_listed"] = bool(sl)
    row["manufacturer"] = next((p.get("sl", {}).get("holder") for p in sl if p.get("sl", {}).get("holder")),
                               product["manufacturer"] if product else None)
    if product:
        row["composition"] = [i["name_en"] for i in product["ingredients"]]
        row["composition_source"] = {"title": product["source_title"], "version": product["source_version"],
                                     "url": product["source_url"], "formulation": entry.get("unisante_formulation")}
        row["live"] = product["vaccine_type"] == "live"
        row["notes"].append("Composition: the allergy database lists what the product information names; a "
                            "missing entry does not prove the product is free of it.")
    else:
        row["notes"].append("No composition data in the allergy database: excipients and allergens are unknown "
                            "here (that is not the same as allergen-free).")
    source_ids = {f["source"] for f in facts.values()}
    row["sources"] = [_source(s) for s in sorted(source_ids)]
    if person is None:
        return row

    verdicts = []
    # Age approval (verified facts only)
    months = age_months(person, today)
    approval = entry.get("facts", {}).get("min_age_months")
    if approval and months is not None and months < approval["value"]:
        verdicts.append((UNSUITABLE, f"Approved from {facts['min_age_months']['value']}; the person is younger "
                                     f"({_source(approval['source'])['title']})."))
    elif not approval:
        verdicts.append((VERIFY, "Approved age not stated in the verified sources: check the product information."))
    # Allergies
    if allergies is None:
        verdicts.append((VERIFY, "Allergies are not recorded: ask and record them before choosing a product."))
    elif allergies:
        names_by_code = _allergy_names()
        if product:
            codes = {i["code"] for i in product["ingredients"]}
            found = [names_by_code.get(c, c) for c in allergies if c in codes]
            row["allergens_found"] = found
            if found:
                verdicts.append((UNSUITABLE, f"Contains {', '.join(found)}, to which the person is allergic "
                                             f"(allergy database: {product['source_title']})."))
            elif "may differ" in (entry.get("unisante_formulation") or ""):
                verdicts.append((VERIFY, f"The allergy database describes another formulation "
                                         f"({entry['unisante_formulation']}): check the current product "
                                         f"information for {', '.join(names_by_code.get(c, c) for c in allergies)}."))
        else:
            verdicts.append((VERIFY, "No composition data: the person's allergies cannot be checked here. "
                                     "Check the product information."))
    # Live vaccines
    if row["live"]:
        if any(groups.get(g) for g in LIVE_EXCLUDED_BY):
            verdicts.append((UNSUITABLE, "Live vaccine: not for pregnancy or immunodeficiency."))
        elif any(g not in groups for g in ("Pregnant", "Immunodeficiency")):
            verdicts.append((VERIFY, "Live vaccine: pregnancy and immunodeficiency must be excluded first."))
    if entry.get("unverified"):
        verdicts.append((VERIFY, entry["unverified"]))
    rank = {UNSUITABLE: 2, VERIFY: 1}
    row["suitability"] = max((v for v, _ in verdicts), key=lambda v: rank[v], default=SUITABLE)
    row["reasons"] = [text for verdict, text in verdicts if verdict == row["suitability"]] + \
                     [text for verdict, text in verdicts if verdict != row["suitability"]]
    return row


def preferences(vaccine, person, today=None):
    """Product preferences of the verified sources for this person (e.g. BAG: high-dose influenza from 75)"""
    found = []
    for pref in _info().get("product_preferences", []):
        if pref["vaccine"] != vaccine:
            continue
        applies = condition(pref["applies_if"], person, today) if person else None
        found.append({"summary": pref["summary"], "prefer": pref["prefer"], "applies": applies,
                      "missing": _unanswered(pref["applies_if"], person) if applies is None and person else [],
                      "quote": pref["quote"], "source": _source(pref["source"])})
    return found


def key_differences(rows, prefs, person):
    """The differences between the products that matter for this person, most important first"""
    out = []

    def names(items):
        return ", ".join(r["product"] for r in items)

    allergic = [r for r in rows if r["allergens_found"]]
    if allergic:
        out.append({"topic": "Allergy compatibility", "text": "; ".join(
            f"{r['product']} contains {', '.join(r['allergens_found'])}" for r in allergic)
            + ". The person is allergic to it.", "sources": ["allergy database"]})
    by_age = [r for r in rows if any(t.startswith("Approved from") for t in r["reasons"])
              and r["suitability"] == UNSUITABLE]
    if by_age:
        out.append({"topic": "Age eligibility", "text": "; ".join(f"{r['product']}: approved from "
                                                                 f"{r['facts']['min_age_months']['value']}" for r in by_age)
                    + " (the person is younger).", "sources": sorted({r["facts"]["min_age_months"]["source"] for r in by_age})})
    doses = {}
    for r in rows:
        if "dose_class" in r["facts"]:
            doses.setdefault(r["facts"]["dose_class"]["value"], []).append(r)
    if len(doses) > 1:
        text = "; ".join(f"{kind}: {names(items)}" for kind, items in doses.items())
        for pref in prefs:
            if pref["prefer"]["fact"] == "dose_class":
                verdict = {True: "applies to this person", False: "does not apply to this person",
                           None: "cannot be decided yet" + (f" (answer: {', '.join(pref['missing'])})"
                                                            if pref["missing"] else "")}[pref["applies"]]
                text += f". {pref['summary']}: {verdict if person else 'depends on age and risk factors'}"
        out.append({"topic": "Standard-dose vs high-dose", "text": text + ".",
                    "sources": sorted({r["facts"]["dose_class"]["source"] for rs in doses.values() for r in rs})
                    + [p["source"]["id"] for p in prefs]})
    adjuvanted = [r for r in rows if r["facts"].get("adjuvanted", {}).get("value") == "adjuvanted"]
    unknown = [r for r in rows if "adjuvanted" not in r["facts"]]
    if adjuvanted or len(rows) > 1:
        text = (f"Adjuvanted: {names(adjuvanted)}. " if adjuvanted else "") + \
               (f"Adjuvant not stated in the verified sources for: {names(unknown)}." if unknown else "")
        out.append({"topic": "Adjuvanted vs non-adjuvanted", "text": text.strip(),
                    "sources": sorted({r["facts"]["adjuvanted"]["source"] for r in adjuvanted})})
    technologies = {}
    for r in rows:
        if "technology" in r["facts"]:
            technologies.setdefault(r["facts"]["technology"]["value"], []).append(r)
    if len(technologies) > 1:
        out.append({"topic": "Vaccine technology", "text": "; ".join(f"{k}: {names(v)}" for k, v in technologies.items()) + ".",
                    "sources": sorted({r["facts"]["technology"]["source"] for v in technologies.values() for r in v})})
    elif len(technologies) == 1 and len(rows) > 1:
        [(kind, items)] = technologies.items()
        out.append({"topic": "Vaccine technology", "text": f"Same technology ({kind}) for {names(items)}.",
                    "sources": sorted({r["facts"]["technology"]["source"] for r in items})})
    no_data = [r for r in rows if r["composition"] is None]
    other = [r for r in rows if r["composition_source"] and "may differ" in (r["composition_source"]["formulation"] or "")]
    if no_data or other:
        text = (f"No composition data for {names(no_data)}. " if no_data else "") + \
               (f"Composition data describes an earlier formulation for {names(other)}." if other else "")
        out.append({"topic": "Composition data", "text": text.strip(), "sources": ["allergy database"]})
    limited = [r for r in rows if r.get("specific_limitation")]
    if limited and len(limited) < len(rows):
        out.append({"topic": "Reimbursement", "text": f"Specific SL limitation: {names(limited)}; the others have "
                                                       "only the general vaccine conditions (KLV Art. 12a).",
                    "sources": ["BAG Spezialitätenliste"]})
    return out


def compare(person, vaccine, check=None, today=None, products=None):
    """The products of a vaccine, sorted into suitable / verify / unsuitable for the person"""
    entries = resolve_products(products, vaccine) if products else catalogue(vaccine)
    if not entries:
        return {"vaccine": vaccine, "products": [], "note": "No product of this vaccine in the Copilot's sources."}
    composition = {}
    for component in {e.get("component") or vaccine for e in entries}:
        try:
            composition.update(_composition(component))
        except Exception:
            pass
    rows = [product_row(e, person, today, composition) for e in entries]
    for row, entry in zip(rows, entries):
        packs = _sl_packs(entry.get("sl_name_prefix"), PRICE_GROUP.get(vaccine))
        row["specific_limitation"] = any(l["id"] != GENERAL_LIMITATION and l["id"] != "TEILPACKUNG"
                                         and not l["id"].startswith("GRANDFR") and not l["id"].endswith(".GF")
                                         for p in packs for l in p.get("sl", {}).get("limitations", []))
        prices = [p["publicPriceCHF"] for p in packs if p["doses"] == 1 and not p["partialPack"]]
        row["price_from_chf"] = min(prices) if prices else None
    prefs = preferences(vaccine, person, today)
    for pref in prefs:
        for row, entry in zip(rows, entries):
            fact = entry.get("facts", {}).get(pref["prefer"]["fact"])
            row["preferred_by_source"] = bool(fact and fact["value"] == pref["prefer"]["value"] and pref["applies"])
    groups = {SUITABLE: [], VERIFY: [], UNSUITABLE: []}
    for row in rows:
        groups.setdefault(row["suitability"] or SUITABLE, []).append(row["product"])
    recommendation = None
    for pref in prefs:
        preferred = [r for r in rows if r.get("preferred_by_source") and r["suitability"] != UNSUITABLE]
        if pref["applies"] and preferred:
            recommendation = {"products": [r["product"] for r in preferred],
                              "reason": pref["summary"], "quote": pref["quote"], "source": pref["source"],
                              "note": "A recommendation of the product type by the source, not of a brand. "
                                      "The pharmacist chooses."}
    return {"vaccine": vaccine, "patient_specific": person is not None,
            "suitable": groups[SUITABLE], "verify": groups[VERIFY], "unsuitable": groups[UNSUITABLE],
            "key_differences": key_differences(rows, prefs, person), "preferences": prefs,
            "recommendation": recommendation, "products": rows,
            "always_verify": ALWAYS_VERIFY if person else []}


# --- Eligibility ----------------------------------------------------------------------------------

def assess(person, vaccine, check, today=None):
    """Eligibility of the person in the form for one vaccine, from the rule engine and the products"""
    if not person:
        raise ValueError("No person shared: tick 'Share this person's details' in the chat")
    result = check({**person, "vaccines": [vaccine]})
    answers = [a for a in result["answers"] if a["vaccine"] == vaccine]
    products = compare(person, vaccine, check, today)
    groups = person.get("groups") or {}
    missing, precautions, contra, reasons = [], [], [], []

    if person.get("allergies") is None:
        missing.append("Allergies are not recorded. Ask about allergies (e.g. egg protein, antibiotics such as "
                       "neomycin or gentamicin, latex, formaldehyde) and enter them in the form.")
    for question in result.get("questions") or []:
        text = question if isinstance(question, str) else (question.get("group") or question.get("text") or str(question))
        missing.append(f"Open question in the form: {text}")
    for a in answers:
        for q in a.get("questions") or []:
            text = q if isinstance(q, str) else (q.get("group") or q.get("text") or str(q))
            line = f"Open question in the form: {text}"
            if line not in missing:
                missing.append(line)
        if a["status"] == "INFO_MISSING":
            missing.append(f"{a['component']}: {a['reason']}")

    rows = products["products"]
    medical = [r for r in rows if r["suitability"] == UNSUITABLE and (r["allergens_found"] or r["live"])]
    by_age = [r for r in rows if r["suitability"] == UNSUITABLE and r not in medical]
    usable = [r for r in rows if r["suitability"] != UNSUITABLE]
    if rows and not usable:
        if medical:
            contra.append("Every product in the sources is unsuitable: "
                          + "; ".join(f"{r['product']}: {r['reasons'][0]}" for r in rows))
        else:
            contra.append("No product is approved for this person: "
                          + "; ".join(f"{r['product']}: {r['reasons'][0]}" for r in by_age))
    suitable = [r for r in rows if r["suitability"] == SUITABLE]
    if usable and not suitable:   # only products whose suitability is not established
        missing.append("No product is confirmed suitable yet: verify "
                       + "; ".join(f"{r['product']} ({r['reasons'][0]})" for r in usable))
    if medical and usable:
        precautions.append("Some products are excluded for this person: "
                           + "; ".join(f"{r['product']} ({r['reasons'][0]})" for r in medical))
    if person.get("allergies"):
        precautions.append("The person has recorded allergies: observe after vaccination and confirm the "
                           "chosen product's excipients in the product information.")
    for group in ("Pregnant", "Immunodeficiency", "Severe immunodeficiency"):
        if groups.get(group):
            precautions.append(f"{group}: a doctor must decide (see pharmacy permission).")
    if not rows:
        missing.append("No product data for this vaccine in the Copilot's sources.")

    if contra:
        cls = CONTRAINDICATED
        reasons = contra
    elif missing:
        cls = INSUFFICIENT
        reasons = ["Essential information is missing, so eligibility is not assumed."]
    elif precautions:
        cls = PRECAUTIONS
        reasons = precautions
    else:
        cls = ELIGIBLE
        reasons = ["No contraindication found in the recorded information: age, allergies, risk groups "
                   "and vaccination record were checked against the rules and the product data."]

    recommendation = [{"component": a["component"], "status": a["status"], "due": a["due"], "reason": a["reason"],
                       "next_dose_date": a["next_dose_date"], "rule_source": a.get("rule_source")} for a in answers]
    permission = [{"component": a["component"], "pharmacy_allowed": a["pharmacy_allowed"],
                   "doctor_reasons": a["doctor_reasons"], "other_cantons": a.get("other_cantons"),
                   "canton": person.get("canton")} for a in answers]
    insurance = [{"component": a["component"], "insurance_status": a["insurance_status"],
                  "insurance_from": a.get("insurance_from"), "insurance_until": a.get("insurance_until")}
                 for a in answers]
    # The rule engine knows only the products of the allergy database: say so where that changes its answer
    conflicts = []
    unknown_to_engine = [r["product"] for r in usable if r["composition"] is None]
    for a in answers:
        if a["pharmacy_allowed"] == "NO_DOCTOR_NEEDED" and unknown_to_engine and any(
                "allergic" in reason for reason in a["doctor_reasons"]):
            conflicts.append(f"The rule engine requires a doctor because every product in the allergy database "
                             f"contains an allergen of the person. {', '.join(unknown_to_engine)} is not in that "
                             "database: if its product information confirms it is free of the allergen, discuss "
                             "with the canton's rules whether the pharmacy may give it.")
        conflicts += a.get("conflicts") or []
    sources = []
    for a in answers:
        for s in a.get("sources") or []:
            entry = {k: s.get(k) for k in ("title", "version", "url", "page")}
            if entry not in sources:
                sources.append(entry)
    return {
        "vaccine": vaccine,
        "eligibility": {"class": cls, "label": CLASSES[cls], "reasons": reasons, "precautions": precautions},
        "follow_up_questions": missing,
        "conflicts": conflicts,
        "recommendation": recommendation,
        "pharmacy_permission": permission,
        "insurance_klv": insurance,
        "products": {k: products[k] for k in ("suitable", "verify", "unsuitable", "recommendation")},
        "considered": {"age": person.get("birth_date") is not None,
                       "allergies": "not recorded" if person.get("allergies") is None else "recorded",
                       "risk_groups_answered": len(groups), "vaccination_record": bool(person.get("has_record")),
                       "not_recorded_in_app": ["previous adverse reactions", "acute illness today"]},
        "always_verify": ALWAYS_VERIFY,
        "sources": sources,
        "_compare": products,   # for the page's product cards; not sent to the model
    }


# --- Reimbursement (BAG Spezialitätenliste) -------------------------------------------------------

def _normalise(text):
    return re.sub(r"\s+", " ", text or "").strip()


def evaluate_limitation(limitation, person, today=None):
    """A product-specific limitation checked against the person, where a verified rule exists and the SL
    text is still the one the rule was written for"""
    rules = _info().get("sl_limitation_rules", {})
    rule = rules.get(limitation.get("id"))
    if limitation.get("id") == GENERAL_LIMITATION:
        return {"result": "general", "text": "General condition for all vaccines: reimbursed only as defined "
                "in KLV Art. 12a and within the Swissmedic approval; not for occupational or travel indications."}
    if not rule:
        return {"result": "verify", "text": "No automatic check for this limitation: read the text."}
    if hashlib.sha256(_normalise(limitation.get("text")).encode()).hexdigest() != rule["text_sha256"]:
        return {"result": "verify", "text": "The SL text has changed since the check was verified: read the "
                "current text. No automatic result."}
    if rule.get("met_if") is None or person is None:
        return {"result": "verify", "text": rule["verify"]}
    met = condition(rule["met_if"], person, today)
    if met is True:
        return {"result": "met", "text": f"Met on the recorded information. {rule['verify']}"}
    if met is False:
        return {"result": "not_met", "text": "Not met on the recorded information (age or risk group)."}
    return {"result": "verify", "text": "Depends on information not recorded yet: "
            + ", ".join(_unanswered(rule["met_if"], person)) + f". {rule['verify']}"}


def reimbursement(person, names=None, vaccine=None, check=None, today=None):
    """SL entries of products (names) or of every product of a vaccine. The lookups are local and
    indexed (UI/vaccine-prices.json, kept current by SLSync), so a bulk lookup needs no requests."""
    if not names and not vaccine:
        raise ValueError("Give product names or a vaccine")
    entries = resolve_products(names, vaccine) if names else catalogue(vaccine)
    status = SYNC.status(today)
    release = status["release"]
    insurance = None
    if person and check and (vaccine or entries):
        target = vaccine or entries[0]["vaccine"]
        try:
            answers = [a for a in check({**person, "vaccines": [target]})["answers"] if a["vaccine"] == target]
            insurance = [{"component": a["component"], "insurance_status": a["insurance_status"]} for a in answers]
        except (ValueError, KeyError):
            insurance = None
    items = []
    for entry in entries:
        packs = _sl_packs(entry.get("sl_name_prefix"), PRICE_GROUP.get(entry["vaccine"]))
        link = SL_SEARCH.format(urllib.parse.quote(entry["brand"]))
        if not packs:
            items.append({"product": entry["brand"], "found": False, "official_link": link,
                          "note": f"Not found in the SL release {release}: no reimbursed price. Check the official "
                                  "list (link)."})
            continue
        pack_rows = []
        for p in packs:
            sl = p.get("sl") or {}
            limitations = []
            for limitation in sl.get("limitations", []):
                if limitation["id"] in ("TEILPACKUNG",) or limitation["id"].startswith("GRANDFR") \
                        or limitation["id"].endswith(".GF"):
                    kind = "pack"
                else:
                    kind = "general" if limitation["id"] == GENERAL_LIMITATION else "specific"
                limitations.append({"id": limitation["id"], "kind": kind, "text": limitation.get("text"),
                                    "valid_from": limitation.get("validFrom"),
                                    "valid_until": limitation.get("validUntil"),
                                    "check": evaluate_limitation(limitation, person, today) if kind == "specific"
                                    else None})
            pack_rows.append({
                "name": p["name"], "pack": p["pack"], "doses": p["doses"], "partial_pack": p["partialPack"],
                "gtin": p["gtin"], "atc": p["atc"], "public_price_chf": p["publicPriceCHF"],
                "price_valid_from": p["priceValidFrom"], "sl_status": sl.get("status"),
                "listing_status": sl.get("listingStatus"), "listed_from": sl.get("listedFrom"),
                "listed_until": sl.get("listedUntil"), "reimbursement_until": sl.get("reimbursementUntil"),
                "cost_share_percent": sl.get("costSharePercent"), "holder": sl.get("holder"),
                "dossier": sl.get("dossier"), "limitations": limitations,
                "missing": [label for label, key in (("SL status", "status"), ("listing dates", "listedFrom"))
                            if not sl.get(key)]})
        pack_rows.sort(key=lambda r: (r["doses"] != 1, r["partial_pack"], r["public_price_chf"]))
        specific = [l for r in pack_rows for l in r["limitations"] if l["kind"] == "specific"]
        checks = {l["check"]["result"] for l in specific}
        verdict = ("no product-specific limitation" if not specific else
                   "limitation not met" if "not_met" in checks else
                   "limitation to verify" if "verify" in checks else "limitation met on recorded information")
        items.append({"product": entry["brand"], "found": True, "official_link": link, "packs": pack_rows,
                      "single_dose_price_chf": next((r["public_price_chf"] for r in pack_rows
                                                     if r["doses"] == 1 and not r["partial_pack"]), None),
                      "limitation_summary": verdict if person else ("product-specific limitation" if specific
                                                                    else "no product-specific limitation")})
    return {"source": status, "products": items,
            "insurance_klv": insurance,
            "cost_notes": [
                "Vaccine price: the SL public price is a maximum price (Art. 52 KVG) for the vaccine only.",
                "Administration: the pharmacy's service fee is separate and not in the SL; it is set in the "
                "app's price list (Price list).",
                "Out-of-pocket: depends on the person's deductible (franchise), cost share and insurance model; "
                "it cannot be worked out from the SL. The SL cost-share field is shown as published.",
                "SL inclusion does not guarantee that a person's insurance pays: KLV Art. 12a conditions and "
                "the limitations must be met, and the insurer decides."]}


# --- For the language model -----------------------------------------------------------------------

def for_model(value, aliases=None):
    """A tool result as the model may see it: without the page-only parts, allergen names of the person
    as their aliases, and personal dates hidden (aliases.hide)"""
    if isinstance(value, dict):
        value = {k: v for k, v in value.items() if not k.startswith("_")}
        if aliases and "allergens_found" in value:
            value["allergens_found"] = [aliases.allergens.get(n) or aliases.add("allergen", n)
                                        for n in value["allergens_found"]]
        return {k: for_model(v, aliases) for k, v in value.items()}
    if isinstance(value, list):
        return [for_model(v, aliases) for v in value]
    return value


def hide(result, aliases):
    """for_model, then the person's values as aliases: their allergen names in any text become
    {allergyN} (the page fills the value in), their dates the date aliases (aliases.hide)"""
    value = for_model(result, aliases)
    if not aliases:
        return value
    names = sorted(aliases.allergens.items(), key=lambda pair: -len(pair[0]))

    def swap(item):
        if isinstance(item, dict):
            return {k: swap(v) for k, v in item.items()}
        if isinstance(item, list):
            return [swap(v) for v in item]
        if isinstance(item, str):
            for name, alias in names:
                item = item.replace(name, "{" + alias + "}") if item != alias else item
        return item
    return aliases.hide(swap(value))


def card(kind, result):
    """What the page shows next to the answer: built from the tool result, not from the model's text"""
    if kind == "assess":
        data = {k: v for k, v in result.items() if k != "_compare"}
        return [{"type": "assessment", "data": data}, {"type": "products", "data": result["_compare"]}]
    if kind == "compare":
        return [{"type": "products", "data": result}]
    if kind == "reimbursement":
        return [{"type": "reimbursement", "data": result}]
    return []

