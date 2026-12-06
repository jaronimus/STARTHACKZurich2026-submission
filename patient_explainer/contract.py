"""Input contract for the patient explainer.

The explainer never decides anything medical. It only receives the structured
per-vaccine result produced by the deterministic rule engine (see GSK_Case.md,
section 9.3) and turns it into plain language. This module parses and validates
that result so that malformed input fails loudly instead of being guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any

STATUSES = ("UP_TO_DATE", "BOOSTER_DUE", "CATCH_UP_NEEDED", "INFO_MISSING")
PHARMACY_ALLOWED = ("YES", "NO_DOCTOR_NEEDED", "UNKNOWN")
INSURANCE = ("COVERED", "NOT_COVERED", "UNKNOWN")
# Kind of rule behind a dose that is due (VaccineTree.recommended_because)
RECOMMENDED_BECAUSE = ("age", "risk", "booster", "catch_up")


class ContractError(ValueError):
    """Raised when a rule-engine result does not match the contract."""


@dataclass(frozen=True)
class Source:
    doc: str
    version: str | None = None
    date: str | None = None
    passage: str | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Source":
        if not isinstance(d, dict) or not d.get("doc"):
            raise ContractError(f"source needs a 'doc' field: {d!r}")
        return cls(
            doc=str(d["doc"]),
            version=_opt_str(d.get("version")),
            date=_opt_str(d.get("date")),
            passage=_opt_str(d.get("passage")),
        )


@dataclass(frozen=True)
class VaccineResult:
    vaccine: str
    status: str
    pharmacy_allowed: str
    due: bool | None = None
    next_dose_date: date | None = None
    doctor_needed_flags: tuple[str, ...] = ()
    insurance: str = "UNKNOWN"
    sources: tuple[Source, ...] = field(default_factory=tuple)
    given_today: bool = False   # a dose was given at this visit; the result already counts it
    # A doctor saw the patient and approved this vaccination: the pharmacy may give it although
    # the rules need a doctor (pharmacy_allowed stays NO_DOCTOR_NEEDED, as the engine said)
    doctor_approved: bool = False
    # When insurance pays by age (KLV): first day if it does not pay yet, last day if it stops later
    insurance_from: date | None = None
    insurance_until: date | None = None
    # Canton codes where a pharmacy may give it without a doctor (needs a new consultation there)
    other_cantons: tuple[str, ...] = ()
    # Why the plan recommends a dose that is due: age, risk, booster or catch_up. None if not due
    recommended_because: str | None = None

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "VaccineResult":
        if not isinstance(d, dict):
            raise ContractError(f"result must be an object: {d!r}")
        vaccine = d.get("vaccine")
        if not vaccine:
            raise ContractError(f"result without 'vaccine': {d!r}")

        status = d.get("status")
        if status not in STATUSES:
            raise ContractError(f"{vaccine}: unknown status {status!r}")

        allowed = d.get("pharmacy_allowed", "UNKNOWN")
        if allowed not in PHARMACY_ALLOWED:
            raise ContractError(f"{vaccine}: unknown pharmacy_allowed {allowed!r}")

        insurance = d.get("insurance") or "UNKNOWN"
        if insurance not in INSURANCE:
            raise ContractError(f"{vaccine}: unknown insurance {insurance!r}")

        due = d.get("due")
        if due is not None and not isinstance(due, bool):
            raise ContractError(f"{vaccine}: 'due' must be true/false/null")

        nd = d.get("next_dose_date")
        try:
            next_dose = date.fromisoformat(nd) if nd else None
        except (TypeError, ValueError) as exc:
            raise ContractError(f"{vaccine}: bad next_dose_date {nd!r}") from exc

        periods = {}
        for key in ("insurance_from", "insurance_until"):
            value = d.get(key)
            try:
                periods[key] = date.fromisoformat(value) if value else None
            except (TypeError, ValueError) as exc:
                raise ContractError(f"{vaccine}: bad {key} {value!r}") from exc

        flags = d.get("doctor_needed_flags") or []
        if not isinstance(flags, list):
            raise ContractError(f"{vaccine}: doctor_needed_flags must be a list")

        sources = tuple(Source.from_dict(s) for s in d.get("sources") or [])

        given_today = d.get("given_today", False)
        if not isinstance(given_today, bool):
            raise ContractError(f"{vaccine}: 'given_today' must be true/false")

        doctor_approved = d.get("doctor_approved", False)
        if not isinstance(doctor_approved, bool):
            raise ContractError(f"{vaccine}: 'doctor_approved' must be true/false")

        other = d.get("other_cantons") or []
        if not isinstance(other, list) or not all(isinstance(c, str) and c for c in other):
            raise ContractError(f"{vaccine}: other_cantons must be a list of canton codes")

        because = d.get("recommended_because")
        if because is not None and because not in RECOMMENDED_BECAUSE:
            raise ContractError(f"{vaccine}: unknown recommended_because {because!r}")

        return cls(
            vaccine=str(vaccine),
            status=status,
            pharmacy_allowed=allowed,
            due=due,
            next_dose_date=next_dose,
            doctor_needed_flags=tuple(str(f) for f in flags),
            insurance=insurance,
            sources=sources,
            given_today=given_today,
            doctor_approved=doctor_approved,
            **periods,
            other_cantons=tuple(dict.fromkeys(other)),
            recommended_because=because,
        )


def parse_results(payload: Any) -> tuple[date | None, list[VaccineResult]]:
    """Accept either a list of results or {"reference_date": ..., "results": [...]}."""
    ref: date | None = None
    if isinstance(payload, dict):
        rd = payload.get("reference_date")
        if rd:
            try:
                ref = date.fromisoformat(rd)
            except ValueError as exc:
                raise ContractError(f"bad reference_date {rd!r}") from exc
        payload = payload.get("results")
    if not isinstance(payload, list):
        raise ContractError("expected a list of vaccine results")
    results = [VaccineResult.from_dict(r) for r in payload]
    seen: set[str] = set()
    for r in results:
        if r.vaccine in seen:
            raise ContractError(f"duplicate result for vaccine {r.vaccine!r}")
        seen.add(r.vaccine)
    return ref, results


def _opt_str(v: Any) -> str | None:
    return None if v is None else str(v)
