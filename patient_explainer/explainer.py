"""Turn rule-engine results into a neutral, plain-language patient explanation.

Design rules (GSK_Case.md, R6/R7/R8 and section 9.6):
* No medical reasoning happens here. Every fact (status, date, permission,
  insurance) comes from the rule-engine result; this module only selects a
  pre-written sentence for it.
* All languages are produced from the same structured decision. Only the
  wording differs, so DE and FR can never disagree on content.
* No LLM, no free text from the input reaches the patient: vaccine names come
  from our own generic (brand-free) registry, and the output is checked by the
  neutrality guard before it is returned.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from functools import lru_cache
from importlib import resources
from typing import Any

from .contract import VaccineResult, parse_results
from .estimate import Estimate, build_estimate, parse_estimate
from .neutrality import assert_neutral

LANGS = ("de", "fr", "en", "it")

# Order in which groups are shown to the patient: what to act on first.
CATEGORIES = ("given", "action", "doctor", "missing", "ok")
DUE = ("BOOSTER_DUE", "CATCH_UP_NEEDED")

MORE_INFO_URL = "https://www.infovac.ch"  # approved patient source L01


@dataclass
class ExplainedVaccine:
    vaccine: str
    category: str            # action | doctor | missing | ok
    status: str              # rule-engine status, unchanged
    next_dose_date: str | None
    name: str
    about: str
    status_text: str
    next_text: str | None
    where_text: str | None
    cost_text: str | None
    help_text: str | None
    elsewhere_text: str | None = None   # other cantons where a pharmacy may give it
    why_text: str | None = None         # why the plan recommends a dose that is due
    side_effects_text: str | None = None   # Infovac, only for doses given today or due
    info_url: str | None = None         # Infovac page, printed as a QR code: due, not given today


@dataclass
class Explanation:
    lang: str
    issued: str
    title: str
    intro: str
    issued_text: str
    summary: list[str]
    sections: list[dict[str, Any]]          # [{category, heading, items: [ExplainedVaccine]}]
    footer: list[str]
    sources_heading: str
    sources: list[str]
    warnings: list[str] = field(default_factory=list)  # for the pharmacist, not printed
    estimate: Estimate | None = None        # only when doses were given today and priced
    pharmacist: str | None = None           # name of the advising pharmacist, printed at the signature
    pharmacy: str | None = None             # name of the pharmacy, printed at the top
    patient_text: str | None = None         # name and/or date of birth, only if the pharmacist added them

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def items(self) -> list[ExplainedVaccine]:
        return [it for s in self.sections for it in s["items"]]


# --------------------------------------------------------------------------- data


@lru_cache(maxsize=None)
def load_locale(lang: str) -> dict[str, str]:
    if lang not in LANGS:
        raise ValueError(f"unsupported language {lang!r}; use one of {LANGS}")
    text = resources.files(__package__).joinpath(f"locales/{lang}.json").read_text("utf-8")
    return json.loads(text)


@lru_cache(maxsize=None)
def load_meta() -> dict[str, Any]:
    text = resources.files(__package__).joinpath("vaccines.json").read_text("utf-8")
    return json.loads(text)


def load_vaccines() -> dict[str, Any]:
    return load_meta()["vaccines"]


@lru_cache(maxsize=None)
def load_cantons() -> dict[str, dict[str, str]]:
    text = resources.files(__package__).joinpath("cantons.json").read_text("utf-8")
    return json.loads(text)["cantons"]


def more_info_url(vaccine: str, lang: str) -> str:
    """Infovac page for this vaccine in the patient's language, else the Infovac home page."""
    return load_vaccines()[vaccine].get("infovac", {}).get(lang) or MORE_INFO_URL


def canton_names(codes: tuple[str, ...], lang: str) -> str:
    registry = load_cantons()
    unknown = [c for c in codes if c not in registry]
    if unknown:
        raise ValueError(f"no patient wording for canton(s) {unknown}; add them to cantons.json")
    return ", ".join(sorted(registry[c][lang] for c in codes))


def format_date(d: date, lang: str) -> str:
    # Swiss convention is dd.mm.yyyy in all four national/working languages.
    return d.strftime("%d.%m.%Y")


# ----------------------------------------------------------------------- decision


def categorise(r: VaccineResult) -> tuple[str, list[str]]:
    """Language-independent grouping of one result. Returns (category, warnings).

    Conservative on contradictions: if the engine flags a doctor-needed reason
    but still says the pharmacy may vaccinate, the patient is told a doctor is
    needed and the pharmacist gets a warning.
    """
    warnings: list[str] = []
    doctor = r.pharmacy_allowed == "NO_DOCTOR_NEEDED" or bool(r.doctor_needed_flags)
    if r.doctor_needed_flags and r.pharmacy_allowed == "YES":
        warnings.append(
            f"{r.vaccine}: doctor_needed_flags {list(r.doctor_needed_flags)} but "
            "pharmacy_allowed=YES; shown to patient as 'doctor needed'."
        )
    if r.status == "UP_TO_DATE" and r.due:
        warnings.append(f"{r.vaccine}: status UP_TO_DATE but due=true; status used.")

    if r.given_today:
        if r.status in DUE:
            warnings.append(f"{r.vaccine}: given today, but the engine still says {r.status}. "
                            "Check the record; no next date is printed.")
        elif r.status == "INFO_MISSING":
            warnings.append(f"{r.vaccine}: given today, but the next date could not be calculated "
                            "(information missing). No next date is printed.")
        return "given", warnings
    if r.status == "UP_TO_DATE" and not doctor:
        return "ok", warnings
    # A doctor approved it: the pharmacy may give it, so it is 'possible here' when due
    if r.doctor_approved and r.status in DUE and r.pharmacy_allowed == "NO_DOCTOR_NEEDED":
        return "action", warnings
    if doctor:
        return "doctor", warnings
    # 'Possible here' only when the engine confirmed it; otherwise it is still open
    if r.status == "INFO_MISSING" or r.pharmacy_allowed != "YES":
        return "missing", warnings
    return "action", warnings


def _explain_one(r: VaccineResult, category: str, lang: str, today: date) -> ExplainedVaccine:
    t = load_locale(lang)
    registry = load_vaccines()
    if r.vaccine not in registry:
        raise ValueError(f"no patient wording for vaccine {r.vaccine!r}; add it to vaccines.json")
    v = registry[r.vaccine]
    due_now = category in ("action", "missing") and r.status in DUE

    next_text = None
    if category == "given":
        # Only a date the engine calculated after counting today's dose
        if r.status == "UP_TO_DATE":
            next_text = (t["next_ok_until"].format(date=format_date(r.next_dose_date, lang))
                         if r.next_dose_date else t["next_none"])
    elif r.next_dose_date is not None:
        ds = format_date(r.next_dose_date, lang)
        if r.status == "UP_TO_DATE":
            next_text = t["next_ok_until"].format(date=ds)
        elif r.status != "INFO_MISSING":
            next_text = t["next_now"] if r.next_dose_date <= today else t["next_from"].format(date=ds)
    elif due_now:
        next_text = t["next_now"]

    where_text = None
    cost_text = None
    elsewhere_text = None
    if category == "doctor":
        where_text = t["where_DOCTOR"]
        if r.other_cantons:
            elsewhere_text = t["where_OTHER_CANTONS"].format(
                cantons=canton_names(r.other_cantons, lang))
    elif due_now:   # 'possible here' or 'pharmacist checks', never a claim it is possible
        if category == "action":
            where_text = t["where_APPROVED"] if r.doctor_approved else t["where_YES"]
        else:
            where_text = t["where_UNKNOWN"]

    # Who pays, and from or until when: for doses due now (here or at a doctor's), and for every
    # vaccine insurance will pay for from a later birthday
    if category != "given":
        if r.insurance == "NOT_COVERED" and r.insurance_from:   # open questions: may pay earlier
            cost_text = t["cost_FROM"].format(date=format_date(r.insurance_from, lang))
        elif r.status in DUE and category in ("action", "missing", "doctor"):
            cost_text = t[f"cost_{r.insurance}"]
            if r.insurance == "COVERED" and r.insurance_until:
                cost_text += " " + t["cost_UNTIL"].format(date=format_date(r.insurance_until, lang))

    help_text = t["missing_help"] if r.status == "INFO_MISSING" else None
    if category == "given" and r.doctor_approved:
        help_text = t["given_APPROVED"]

    # Why and side effects only where a dose was given today or is due: the rest is not about a shot
    gets_dose = category == "given" or r.status in DUE
    why_text = (t[f"why_{r.recommended_because}"]
                if r.recommended_because and r.status in DUE and category != "given" else None)

    return ExplainedVaccine(
        vaccine=r.vaccine,
        category=category,
        status=r.status,
        next_dose_date=r.next_dose_date.isoformat() if r.next_dose_date else None,
        name=v["name"][lang],
        about=v["about"][lang],
        status_text=t["status_GIVEN_TODAY"] if category == "given" else t[f"status_{r.status}"],
        next_text=next_text,
        where_text=where_text,
        cost_text=cost_text,
        help_text=help_text,
        elsewhere_text=elsewhere_text,
        why_text=why_text,
        side_effects_text=v["side_effects"][lang] if gets_dose else None,
        # Due but not given today: a QR code to read up on why the plan covers this vaccination
        info_url=more_info_url(r.vaccine, lang) if r.status in DUE and category != "given" else None,
    )


def _infovac_lines(items: list[ExplainedVaccine]) -> list[str]:
    """Infovac, when a side-effect text is printed. The same line in every language, like the other
    sources, so DE and FR stay identical. The page per vaccine is in vaccines.json ('infovac')."""
    if not any(it.side_effects_text for it in items):
        return []
    meta = load_meta()
    return [f"{meta['_source']['doc']}, {meta['_source']['url']}, "
            f"{format_date(date.fromisoformat(meta['_checked']), 'de')}"]


def _source_lines(results: list[VaccineResult]) -> list[str]:
    """Distinct documents (with version/date) behind the answers. No passages:
    the exact passages are shown on the pharmacist view, not the handout."""
    seen: dict[str, None] = {}
    for r in results:
        for s in r.sources:
            parts = [s.doc]
            if s.version:
                parts.append(s.version)
            if s.date and s.date not in (s.version or ""):
                parts.append(s.date)
            seen.setdefault(", ".join(parts), None)
    return list(seen)


# --------------------------------------------------------------------------- API


def explain(payload: Any, lang: str = "de", today: date | None = None,
            estimate: Any = None, pharmacist: str | None = None,
            pharmacy: str | None = None, patient_name: str | None = None,
            birth_date: str | date | None = None) -> Explanation:
    """Build the patient explanation for one language.

    `payload` is a list of rule-engine results or {"reference_date", "results"}.
    `today` defaults to the payload's reference_date, then to date.today().
    `estimate` (see estimate.py) adds the estimated price of today's doses (not an invoice).
    `pharmacist` is the advising pharmacist's name. It is the only free text that reaches
    the patient: it is printed as given (escaped), and it is not medical content, so the
    neutrality guard does not check it. `pharmacy` is the pharmacy's name, printed at the top;
    the same holds for it.
    `patient_name` and `birth_date` (ISO) are optional and printed only when given.
    """
    pharmacist = " ".join(str(pharmacist).split()) if pharmacist else None
    if pharmacist and len(pharmacist) > 80:
        raise ValueError("The pharmacist's name is too long (80 characters at most)")
    pharmacy = " ".join(str(pharmacy).split()) if pharmacy else None
    if pharmacy and len(pharmacy) > 120:
        raise ValueError("The pharmacy's name is too long (120 characters at most)")
    patient_name = " ".join(str(patient_name).split()) if patient_name else None
    if patient_name and len(patient_name) > 80:
        raise ValueError("The patient's name is too long (80 characters at most)")
    if isinstance(birth_date, str):
        birth_date = date.fromisoformat(birth_date) if birth_date else None
    ref, results = parse_results(payload)
    today = today or ref or date.today()
    t = load_locale(lang)

    warnings: list[str] = []
    grouped: dict[str, list[ExplainedVaccine]] = {c: [] for c in CATEGORIES}
    for r in results:
        cat, w = categorise(r)
        warnings.extend(w)
        if not r.sources:
            warnings.append(f"{r.vaccine}: no source attached (R1).")
        grouped[cat].append(_explain_one(r, cat, lang, today))

    sections = [
        {"category": c, "heading": t[f"section_{c}"], "items": grouped[c]}
        for c in CATEGORIES
        if grouped[c]
    ]
    summary = [t[f"summary_{c}"].format(n=len(grouped[c])) for c in CATEGORIES if grouped[c]]

    person = [(t["label_patient"], patient_name),
              (t["label_birth_date"], format_date(birth_date, lang) if birth_date else None)]
    exp = Explanation(
        lang=lang,
        issued=today.isoformat(),
        title=t["title"],
        intro=t["intro"],
        issued_text=t["issued"].format(date=format_date(today, lang)),
        summary=summary,
        sections=sections,
        footer=[t["footer_decide"], t["footer_privacy"], t["footer_more_info"].format(url=MORE_INFO_URL)],
        sources_heading=t["sources_heading"],
        sources=_source_lines(results) + _infovac_lines([it for c in CATEGORIES for it in grouped[c]]),
        warnings=warnings,
        pharmacist=pharmacist,
        pharmacy=pharmacy,
        patient_text=" · ".join(f"{label}: {value}" for label, value in person if value) or None,
    )
    if estimate is not None:
        names = {v: entry["name"][lang] for v, entry in load_vaccines().items()}
        exp.estimate = build_estimate(parse_estimate(estimate, results), t, names,
                                      lambda day: format_date(day, lang))
    assert_neutral(patient_text(exp))
    return exp


def explain_all(payload: Any, langs: tuple[str, ...] = LANGS, today: date | None = None,
                estimate: Any = None, pharmacist: str | None = None,
                pharmacy: str | None = None) -> dict[str, Explanation]:
    return {lang: explain(payload, lang, today, estimate, pharmacist, pharmacy) for lang in langs}


def patient_text(exp: Explanation) -> str:
    """Every string the patient will see, for checks such as the neutrality guard."""
    parts = [exp.title, exp.intro, exp.issued_text, *exp.summary, *exp.footer, exp.sources_heading, *exp.sources]
    for s in exp.sections:
        parts.append(s["heading"])
        for it in s["items"]:
            parts += [it.name, it.about, it.status_text, it.next_text or "", it.where_text or "",
                      it.cost_text or "", it.help_text or "", it.elsewhere_text or "",
                      it.why_text or "", it.side_effects_text or "", it.info_url or ""]
    if exp.estimate:
        est = exp.estimate
        parts += [est.heading, est.col_item, est.col_vaccine, est.col_fee, est.col_amount,
                  est.total_label, est.total, est.source_text or "", est.own_text or "", est.note]
        for line in est.lines:
            parts += [line.label, line.insurance_text or "", line.vaccine_price or "",
                      line.service_fee or "", line.amount]
    return "\n".join(parts)
