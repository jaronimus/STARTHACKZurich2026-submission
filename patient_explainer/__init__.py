"""Part A: Patient Explainer for the Trusted Vaccine Navigator (GSK case)."""

from .contract import ContractError, VaccineResult, parse_results
from .explainer import LANGS, Explanation, explain, explain_all, patient_text
from .info_sheet import InfoSheet, info_sheet, info_text
from .neutrality import NeutralityError, assert_neutral
from .render import info_to_html, info_to_text, to_html, to_text

__all__ = [
    "LANGS", "ContractError", "Explanation", "InfoSheet", "NeutralityError", "VaccineResult",
    "assert_neutral", "explain", "explain_all", "info_sheet", "info_text", "info_to_html",
    "info_to_text", "parse_results", "patient_text",
    "to_html", "to_text",
]
