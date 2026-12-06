"""Information sheet for vaccinations that are possible here but were not given today.

When the patient leaves without a vaccination that the pharmacy could have given (they want to
think about it, decline it, or come back later), they get this sheet to take home. For each such
vaccination it says what the disease is, its possible consequences, why the Swiss vaccination plan
covers it, the possible side effects, and when, where and at what cost it is possible. It adds what
to tell the pharmacist before a vaccination, what to do after one, and what declining means.

Same rules as the handout (explainer.py): no medical decision is made here. The list of vaccinations
is exactly the handout's "Possible here" group (category 'action'), taken from explain(), so the two
documents can never disagree. All wording is pre-written; the neutrality guard checks the result.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from .explainer import explain, load_locale, load_vaccines, more_info_url
from .neutrality import assert_neutral


@dataclass
class InfoItem:
    vaccine: str
    name: str
    about: str
    risk_text: str              # possible consequences of the disease (vaccines.json 'disease_risk')
    side_effects_text: str
    why_text: str | None
    next_text: str | None
    where_text: str | None
    cost_text: str | None
    more_info_url: str


@dataclass
class InfoSheet:
    lang: str
    issued: str
    title: str
    intro: str
    issued_text: str
    summary: str
    items: list[InfoItem]
    before_heading: str
    before: list[str]
    after_heading: str
    after: list[str]
    decide_heading: str
    decide: list[str]
    ack_heading: str
    ack_text: str
    footer: list[str]
    sources_heading: str
    sources: list[str]
    warnings: list[str] = field(default_factory=list)   # for the pharmacist, not printed
    pharmacist: str | None = None
    pharmacy: str | None = None
    patient_text: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def info_sheet(payload: Any, lang: str = "de", today: date | None = None,
               pharmacist: str | None = None, pharmacy: str | None = None,
               patient_name: str | None = None,
               birth_date: str | date | None = None) -> InfoSheet | None:
    """The information sheet in one language, or None when no vaccination is possible here
    without having been given today. Arguments as for explain()."""
    exp = explain(payload, lang, today, pharmacist=pharmacist, pharmacy=pharmacy,
                  patient_name=patient_name, birth_date=birth_date)
    possible = [it for s in exp.sections if s["category"] == "action" for it in s["items"]]
    if not possible:
        return None
    t = load_locale(lang)
    registry = load_vaccines()
    warnings = list(exp.warnings)
    for it in possible:
        if not registry[it.vaccine].get("disease_risk_verified"):
            warnings.append(f"{it.vaccine}: the text on the consequences of the disease is not yet "
                            "checked against Infovac (vaccines.json, disease_risk_verified).")
    items = [InfoItem(
        vaccine=it.vaccine,
        name=it.name,
        about=it.about,
        risk_text=registry[it.vaccine]["disease_risk"][lang],
        side_effects_text=it.side_effects_text or registry[it.vaccine]["side_effects"][lang],
        why_text=it.why_text,
        next_text=it.next_text,
        where_text=it.where_text,
        cost_text=it.cost_text,
        more_info_url=more_info_url(it.vaccine, lang),
    ) for it in possible]

    sheet = InfoSheet(
        lang=lang,
        issued=exp.issued,
        title=t["info_title"],
        intro=t["info_intro"],
        issued_text=exp.issued_text,
        summary=t["info_summary"].format(n=len(items)),
        items=items,
        before_heading=t["info_before_heading"],
        before=[t[k] for k in ("info_before_unwell", "info_before_allergy", "info_before_pregnant",
                               "info_before_immune", "info_before_bleeding")],
        after_heading=t["info_after_heading"],
        after=[t["info_after_wait"], t["info_after_emergency"], t["info_after_contact"]],
        decide_heading=t["info_decide_heading"],
        decide=[t["info_decide_free"], t["info_decide_protection"], t["info_decide_later"]],
        ack_heading=t["info_ack_heading"],
        ack_text=t["info_ack_text"],
        footer=exp.footer,
        sources_heading=exp.sources_heading,
        sources=exp.sources,
        warnings=warnings,
        pharmacist=exp.pharmacist,
        pharmacy=exp.pharmacy,
        patient_text=exp.patient_text,
    )
    assert_neutral(info_text(sheet))
    return sheet


def info_text(sheet: InfoSheet) -> str:
    """Every string the patient will see, for checks such as the neutrality guard."""
    parts = [sheet.title, sheet.intro, sheet.issued_text, sheet.summary, sheet.before_heading,
             *sheet.before, sheet.after_heading, *sheet.after, sheet.decide_heading, *sheet.decide,
             sheet.ack_heading, sheet.ack_text, *sheet.footer, sheet.sources_heading, *sheet.sources]
    for it in sheet.items:
        parts += [it.name, it.about, it.risk_text, it.side_effects_text, it.why_text or "",
                  it.next_text or "", it.where_text or "", it.cost_text or "", it.more_info_url]
    return "\n".join(parts)
