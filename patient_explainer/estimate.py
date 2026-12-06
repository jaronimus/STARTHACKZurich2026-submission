"""Estimated price for the vaccinations given at this visit, printed on the patient handout.

It is a price summary, not an invoice: the final amount is charged at the pharmacy till.
Per line: vaccine price (from the BAG Spezialitätenliste via the app's price list, or the
pharmacy's own price) + the pharmacy's service fee. Product names are never printed (R7).

Only vaccinations the rule-engine result marks as `given_today` can be on it, and every one
of them must be on exactly one line, so no dose is silently left off. One line can cover
several results given with one shot (dTpa = diphtheria-tetanus + pertussis).

Input (all amounts in CHF, as strings or numbers):

    {"lines": [{"vaccines": ["influenza"], "vaccine_price": "26.85", "service_fee": "15.00",
                "own_price": false}, ...],     # own_price: not the SL price (none, or changed)
     "consultation": "15.00",                   # optional, one line for the visit
     "source": {"name": "BAG Spezialitätenliste", "release": "2026-12-02"}}
                                                # needed when a line uses an SL price
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from .contract import ContractError, VaccineResult

MAX_AMOUNT = Decimal("10000")   # catches a typo such as 2500 instead of 25.00


@dataclass
class EstimateLine:
    vaccines: list[str]        # [] for the consultation line
    label: str
    insurance_text: str | None
    vaccine_price: str | None  # formatted, e.g. "CHF 26.85"; None for the consultation
    service_fee: str | None
    amount: str
    own_price: bool


@dataclass
class Estimate:
    heading: str
    col_item: str
    col_vaccine: str
    col_fee: str
    col_amount: str
    lines: list[EstimateLine]
    total_label: str
    total: str
    source_text: str | None    # "Source of vaccine prices: BAG Spezialitätenliste, release 02.12.2026"
    own_text: str | None       # footnote for lines marked with *
    note: str                  # "Estimated price – final amount at the till. Not an invoice."


def _amount(value: Any, what: str) -> Decimal:
    if isinstance(value, bool) or value is None or value == "":
        raise ContractError(f"estimate: {what} needs an amount")
    try:
        d = Decimal(str(value).strip().replace("'", ""))
    except InvalidOperation as exc:
        raise ContractError(f"estimate: {what}: {value!r} is not an amount") from exc
    if not d.is_finite() or d < 0:
        raise ContractError(f"estimate: {what}: amount must be 0 or more")
    if d != d.quantize(Decimal("0.01")):
        raise ContractError(f"estimate: {what}: at most two decimals (Rappen)")
    if d > MAX_AMOUNT:
        raise ContractError(f"estimate: {what}: CHF {d} is too high, check the amount")
    return d.quantize(Decimal("0.01"))


def format_chf(d: Decimal) -> str:
    # Swiss style in every language, so the amounts read the same on DE and FR sheets
    whole, cents = f"{d:.2f}".split(".")
    groups = []
    while len(whole) > 3:
        whole, groups = whole[:-3], [whole[-3:], *groups]
    return "CHF " + "'".join([whole, *groups]) + "." + cents


def _source(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("name"), str) or not data["name"].strip():
        raise ContractError("estimate: a line uses a list price, so 'source' needs the list's name")
    try:
        release = date.fromisoformat(str(data.get("release")))
    except ValueError as exc:
        raise ContractError("estimate: 'source.release' must be a date YYYY-MM-DD") from exc
    return {"name": data["name"].strip(), "release": release}


def parse_estimate(data: Any, results: list[VaccineResult]) -> dict[str, Any]:
    """Language-independent check of the pharmacist's input. Returns
    {"lines": [(vaccines, insurances, vaccine_price, service_fee, own_price)],
     "consultation": Decimal|None, "source": {"name", "release"}|None}."""
    if not isinstance(data, dict):
        raise ContractError("estimate must be an object")
    given = {r.vaccine: r for r in results if r.given_today}
    if not given:
        raise ContractError("estimate: no vaccination was given today, so there is nothing to price")

    lines_in = data.get("lines")
    if not isinstance(lines_in, list):
        raise ContractError("estimate: 'lines' must be a list")
    seen: set[str] = set()
    lines = []
    for line in lines_in:
        if not isinstance(line, dict):
            raise ContractError(f"estimate: bad line {line!r}")
        vaccines = line.get("vaccines")
        if not isinstance(vaccines, list) or not vaccines:
            raise ContractError(f"estimate: a line needs 'vaccines', got {vaccines!r}")
        for vaccine in vaccines:
            if vaccine not in given:
                raise ContractError(f"estimate: {vaccine!r} was not given today and cannot be priced")
            if vaccine in seen:
                raise ContractError(f"estimate: {vaccine!r} is priced twice")
            seen.add(vaccine)
        what = "+".join(vaccines)
        own = line.get("own_price", True)
        if not isinstance(own, bool):
            raise ContractError("estimate: 'own_price' must be true/false")
        lines.append((vaccines, [given[v].insurance for v in vaccines],
                      _amount(line.get("vaccine_price"), f"{what} vaccine price"),
                      _amount(line.get("service_fee"), f"{what} service fee"), own))
    missing = [v for v in given if v not in seen]
    if missing:
        raise ContractError(f"estimate: enter a price for {missing} (given today)")

    consultation = data.get("consultation")
    consultation = None if consultation in (None, "") else _amount(consultation, "consultation")
    source = _source(data.get("source")) if any(not own for *_, own in lines) else None

    # Same order as the handout's "Vaccinated today" section
    order = list(given)
    lines.sort(key=lambda line: order.index(line[0][0]))
    return {"lines": lines, "consultation": consultation, "source": source}


def build_estimate(parsed: dict[str, Any], t: dict[str, str], names: dict[str, str],
                   format_day) -> Estimate:
    lines, total = [], Decimal("0.00")
    for vaccines, insurances, price, fee, own in parsed["lines"]:
        texts = list(dict.fromkeys(t[f"estimate_ins_{i}"] for i in insurances
                                   if f"estimate_ins_{i}" in t))
        lines.append(EstimateLine(
            vaccines=vaccines, label=" + ".join(names[v] for v in vaccines),
            insurance_text=" / ".join(texts) or None,
            vaccine_price=format_chf(price) + (" *" if own else ""), service_fee=format_chf(fee),
            amount=format_chf(price + fee), own_price=own))
        total += price + fee
    if parsed["consultation"] is not None:
        lines.append(EstimateLine(vaccines=[], label=t["estimate_consultation"], insurance_text=None,
                                  vaccine_price=None, service_fee=None,
                                  amount=format_chf(parsed["consultation"]), own_price=False))
        total += parsed["consultation"]
    source = parsed["source"]
    return Estimate(
        heading=t["estimate_heading"], col_item=t["estimate_col_item"],
        col_vaccine=t["estimate_col_vaccine"], col_fee=t["estimate_col_fee"],
        col_amount=t["estimate_col_amount"], lines=lines,
        total_label=t["estimate_total"], total=format_chf(total),
        source_text=source and t["estimate_source"].format(name=source["name"],
                                                           date=format_day(source["release"])),
        own_text=t["estimate_own_price"] if any(line.own_price for line in lines) else None,
        note=t["estimate_note"])
