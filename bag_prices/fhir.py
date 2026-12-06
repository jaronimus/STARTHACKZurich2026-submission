"""Reads the BAG Spezialitätenliste FHIR export (NDJSON: one Bundle per line, CH-EPL profiles).

Per Bundle (one SL preparation):
  MedicinalProductDefinition   ATC code, index therapeuticus, product name per language
  PackagedProductDefinition    one per pack: description, GTIN, packageFor -> the product
  RegulatedAuthorization       type "Reimbursement SL" (756000002003), subject -> the pack,
                               extension reimbursementSL -> productPrice (retail / ex-factory),
                               SL status, listing period, cost share; indication ->
                               regulatedAuthorization-limitation -> ClinicalUseDefinition (the
                               limitation text); contained Organization = authorisation holder

Only product and price data is read. Implementation guide: http://fhir.ch/ig/ch-epl
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

BUNDLE_PROFILE = "http://fhir.ch/ig/ch-epl/StructureDefinition/ch-idmp-bundle"
ATC_SYSTEM = "http://www.whocc.no/atc"
IT_SYSTEM = "http://fhir.ch/ig/ch-epl/CodeSystem/ch-epl-foph-index-therapeuticus"
GTIN_SYSTEM = "urn:oid:2.51.1.1"
REIMBURSEMENT_SL = "756000002003"
PRICE_RETAIL = "756002005001"        # Publikumspreis
PRICE_EX_FACTORY = "756002005002"
VACCINES_IT = "0808"                 # index therapeuticus 08.08 Impfstoffe
LANG_CODES = {"de-CH": "de", "fr-CH": "fr", "it-CH": "it"}


class StructureError(ValueError):
    """The file does not look like the SL export we know: do not publish anything from it."""


@dataclass
class Pack:
    atc: str | None
    names: dict[str, str]            # {"de": ..., "fr": ..., "it": ...}, only those present
    pack: str                        # pack description without the product name
    description: str                 # full SL pack description
    gtin: str | None                 # partial packs (Teilpackung) have none
    public_price: float | None       # CHF incl. VAT, None if the SL gives none
    ex_factory: float | None
    price_date: str | None           # validity of the public price (changeDate)
    vaccine: bool                    # ATC J07 or index therapeuticus 08.08
    problems: list[str] = field(default_factory=list)
    # Reimbursement data of the SL entry (empty when the pack has none), see reimbursement()
    sl: dict = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.names.get("de") or self.names.get("fr") or self.names.get("it") or "?"

    @property
    def key(self) -> str:
        """Stable id across releases: the GTIN, or name + pack for packs without one."""
        return self.gtin or f"{self.name}|{self.pack}"

    @property
    def doses(self) -> int:
        return doses_in(self.pack)

    @property
    def partial(self) -> bool:
        return "teilpackung" in self.description.lower()


def doses_in(pack: str) -> int:
    """Number of doses in a pack: "10 Fertspr 0.25 ml" -> 10, "Fertspr 1 Dos" -> 1, "10 x 0.5 ml" -> 10."""
    text = pack.lower()
    m = (re.search(r"(\d+)\s*x\s", text)
         or re.search(r"(?<![\d.])(\d+)\s*(?:stk|dos|fertspr|fertigspr|durchstf|amp|tb)\b", text))
    return int(m.group(1)) if m and int(m.group(1)) > 0 else 1


def _codes(resource: dict, system: str) -> list[str]:
    return [c.get("code") for cl in resource.get("classification", []) for c in cl.get("coding", [])
            if c.get("system") == system and c.get("code")]


def _names(mpd: dict) -> dict[str, str]:
    names = {}
    for entry in mpd.get("name", []):
        for usage in entry.get("usage", []):
            for coding in usage.get("language", {}).get("coding", []):
                lang = LANG_CODES.get(coding.get("code"))
                if lang and entry.get("productName"):
                    names.setdefault(lang, entry["productName"].strip())
    return names


def _prices(authorization: dict) -> dict[str, tuple[float, str | None]]:
    """{price type code: (value, changeDate)}; for several of one type, the latest."""
    found: dict[str, tuple[float, str | None]] = {}
    for ext in authorization.get("extension", []):
        if not ext.get("url", "").endswith("reimbursementSL"):
            continue
        for price in ext.get("extension", []):
            if not price.get("url", "").endswith("productPrice"):
                continue
            parts = {p.get("url"): p for p in price.get("extension", [])}
            kind = next((c.get("code") for c in parts.get("type", {}).get("valueCodeableConcept", {})
                         .get("coding", [])), None)
            money = parts.get("value", {}).get("valueMoney", {})
            value, when = money.get("value"), parts.get("changeDate", {}).get("valueDate")
            if kind is None or not isinstance(value, (int, float)) or money.get("currency", "CHF") != "CHF":
                continue
            if kind not in found or (when or "") >= (found[kind][1] or ""):
                found[kind] = (float(value), when)
    return found


def _display(ext: dict) -> str | None:
    return next((c.get("display") for c in ext.get("valueCodeableConcept", {}).get("coding", [])), None)


def _fields(extensions: list[dict]) -> dict[str, dict]:
    return {e.get("url", "").rsplit("/", 1)[-1]: e for e in extensions}


def reimbursement(authorization: dict, limitations: dict[str, str]) -> dict:
    """The SL entry of a pack: status, dates, cost share, holder and limitations (texts as the SL
    publishes them). limitations: ClinicalUseDefinition id -> text. Keys with no value are left out."""
    sl: dict = {}
    holder = next((o.get("name") for o in authorization.get("contained", [])
                   if o.get("resourceType") == "Organization" and o.get("name")), None)
    if holder:
        sl["holder"] = holder
    for ext in authorization.get("extension", []):
        if not ext.get("url", "").endswith("reimbursementSL"):
            continue
        f = _fields(ext.get("extension", []))
        period = f.get("listingPeriod", {}).get("valuePeriod", {})
        values = {
            "dossier": f.get("FOPHDossierNumber", {}).get("valueIdentifier", {}).get("value"),
            "status": _display(f.get("status", {})),
            "statusDate": f.get("statusDate", {}).get("valueDate"),
            "listingStatus": _display(f.get("listingStatus", {})),
            "listedFrom": period.get("start"),
            "listedUntil": period.get("end"),
            "firstListed": f.get("firstListingDate", {}).get("valueDate"),
            "reimbursementUntil": f.get("expiryDate", {}).get("valueDate"),
            "costSharePercent": f.get("costShare", {}).get("valueInteger"),
        }
        sl.update({k: v for k, v in values.items() if v is not None})
    found = []
    for indication in authorization.get("indication", []):
        for ext in indication.get("extension", []):
            if not ext.get("url", "").endswith("regulatedAuthorization-limitation"):
                continue
            f = _fields(ext.get("extension", []))
            ref = _ref_id(f.get("limitationIndication", {}).get("valueReference", {}).get("reference", ""))
            period = f.get("period", {}).get("valuePeriod", {})
            item = {"id": ref, "code": f.get("indicationCode", {}).get("valueString"),
                    "status": _display(f.get("status", {})), "validFrom": period.get("start"),
                    "validUntil": period.get("end"),
                    "reimbursementUntil": f.get("reimbursementEndDate", {}).get("valueDate"),
                    "text": limitations.get(ref)}
            found.append({k: v for k, v in item.items() if v is not None})
    if found:
        sl["limitations"] = found
    return sl


def _limitation_texts(resources: list[dict]) -> dict[str, str]:
    texts = {}
    for r in resources:
        if r.get("resourceType") == "ClinicalUseDefinition" and r.get("id"):
            text = (r.get("indication", {}).get("diseaseSymptomProcedure", {}).get("concept", {})
                    .get("text") or "").strip()
            if text:
                texts[r["id"]] = text
    return texts


def _ref_id(reference: str) -> str:
    return reference.rsplit("/", 1)[-1]


def parse_bundle(bundle: dict) -> list[Pack]:
    """All packs of one SL preparation. Raises StructureError if it is not an SL bundle."""
    if not isinstance(bundle, dict) or bundle.get("resourceType") != "Bundle":
        raise StructureError("a line is not a FHIR Bundle")
    resources = [e.get("resource", {}) for e in bundle.get("entry", [])]
    by_type: dict[str, list[dict]] = {}
    for r in resources:
        by_type.setdefault(r.get("resourceType"), []).append(r)
    products = {r.get("id"): r for r in by_type.get("MedicinalProductDefinition", [])}
    if not products:
        raise StructureError("a Bundle has no MedicinalProductDefinition")
    limitations = _limitation_texts(resources)
    reimbursements: dict[str, dict] = {}
    for ra in by_type.get("RegulatedAuthorization", []):
        kind = [c.get("code") for c in ra.get("type", {}).get("coding", [])]
        if REIMBURSEMENT_SL in kind:
            for subject in ra.get("subject", []):
                reimbursements[_ref_id(subject.get("reference", ""))] = ra

    packs = []
    for ppd in by_type.get("PackagedProductDefinition", []):
        refs = [_ref_id(p.get("reference", "")) for p in ppd.get("packageFor", [])]
        mpd = next((products[r] for r in refs if r in products), next(iter(products.values())))
        atc = next(iter(_codes(mpd, ATC_SYSTEM)), None)
        names = _names(mpd)
        vaccine = bool(atc and atc.upper().startswith("J07")) or any(
            c.startswith(VACCINES_IT) for c in _codes(mpd, IT_SYSTEM))
        description = (ppd.get("description") or "").strip()
        pack = description
        for n in names.values():   # "Efluelda ... Fertspr 0.5 ml" -> "Fertspr 0.5 ml"
            if description.startswith(n) and len(description) > len(n):
                pack = description[len(n):].strip()
                break
        gtin = next((i.get("value") for i in ppd.get("packaging", {}).get("identifier", [])
                     if i.get("system") == GTIN_SYSTEM and i.get("value")), None)
        prices = _prices(reimbursements.get(ppd.get("id"), {}))
        public = prices.get(PRICE_RETAIL)
        ex_factory = prices.get(PRICE_EX_FACTORY)
        problems = []
        if ppd.get("id") not in reimbursements:
            problems.append("no SL reimbursement entry")
        if public is None:
            problems.append("no public price")
        packs.append(Pack(
            atc=atc, names=names, pack=pack, description=description, gtin=gtin,
            public_price=public[0] if public else None,
            # 0.00 is what the SL gives partial packs: not a real ex-factory price
            ex_factory=ex_factory[0] if ex_factory and ex_factory[0] > 0 else None,
            price_date=public[1] if public else None, vaccine=vaccine, problems=problems,
            sl=reimbursement(reimbursements[ppd.get("id")], limitations) if ppd.get("id") in reimbursements
            else {}))
    return packs


@dataclass
class FileSummary:
    bundles: int
    profiled: int                    # bundles with the CH-EPL bundle profile
    packs: int
    vaccine_packs: list[Pack]


def read_file(path) -> FileSummary:
    """Reads every line (each must be valid JSON), keeps the vaccine packs."""
    bundles = profiled = packs = 0
    vaccine_packs: list[Pack] = []
    with open(path, encoding="utf-8") as file:
        for number, line in enumerate(file, 1):
            if not line.strip():
                continue
            try:
                bundle = json.loads(line)
            except json.JSONDecodeError as exc:
                raise StructureError(f"line {number} is not valid JSON: {exc.msg}") from exc
            try:
                found = parse_bundle(bundle)
            except StructureError as exc:
                raise StructureError(f"line {number}: {exc}") from exc
            bundles += 1
            profiled += BUNDLE_PROFILE in bundle.get("meta", {}).get("profile", [])
            packs += len(found)
            vaccine_packs += [p for p in found if p.vaccine]
    return FileSummary(bundles, profiled, packs, vaccine_packs)

