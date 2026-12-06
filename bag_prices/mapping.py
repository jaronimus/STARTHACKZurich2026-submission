"""Which of our vaccines an SL product is, from its ATC code (name keywords only as a fallback).

Keys are the price groups the app bills. Meningococcal is split into ACWY and B because they
are two different shots, each billed on its own line. dT (no pertussis) is its own group, so a
plain dT booster is never priced as a dTpa product.
"""

from __future__ import annotations

import re

# Price group -> label (for logs and the README). Order = order in vaccine-prices.json
GROUPS = {
    "influenza": "Influenza",
    "covid19": "COVID-19",
    "tbe": "TBE (FSME)",
    "shingles": "Herpes zoster (shingles)",
    "dtpa": "dTpa booster (± polio)",
    "dt": "dT booster (± polio)",
    "pneumococcal": "Pneumococcal",
    "menacwy": "Meningococcal ACWY",
    "menb": "Meningococcal B",
    "rsv": "RSV",
}

# ATC prefix -> group. The longest matching prefix wins
ATC_RULES = {
    "J07BB": "influenza",
    "J07BN": "covid19",
    "J07BX03": "covid19",
    "J07BA01": "tbe",
    "J07BK03": "shingles",
    "J07AJ5": "dtpa",        # pertussis combinations (dTpa)
    "J07CA02": "dtpa",       # diphtheria-pertussis-poliomyelitis-tetanus (dTpa-IPV)
    "J07AM5": "dt",          # tetanus toxoid combinations with diphtheria (dT)
    "J07CA01": "dt",         # diphtheria-poliomyelitis-tetanus (dT-IPV)
    "J07AL": "pneumococcal",
    "J07AH08": "menacwy",    # tetravalent conjugate
    "J07AH09": "menb",
    "J07BX05": "rsv",
}

# For these the ATC alone does not say which vaccine it is: use the name keywords
AMBIGUOUS_PREFIXES = ("J07AH", "J07BX")

# Lower-case generic name keywords (disease or antigen), checked in this order. No brand names:
# whether a product is included must not depend on which brands we happen to know. A product
# that matches nothing is logged as unmapped for a person to look at
KEYWORDS = (
    ("covid19", ("covid", "sars-cov")),
    ("rsv", ("rsv", "respiratory syncytial", "respiratorisches synzytial", "virus respiratoire syncytial")),
    ("shingles", ("zoster", "zona")),
    ("menb", ("menb", "meningokokken b", "méningocoques b", "meningococcal b", "meningococchi b")),
    ("menacwy", ("acwy", "acyw")),
    ("influenza", ("influenza", "grippe")),
    ("tbe", ("fsme", "tbe", "tick-borne", "zeckenenzephalitis", "encéphalite à tiques")),
    ("pneumococcal", ("pneumokokken", "pneumocoque", "pneumococc")),
)


def _by_keyword(names: list[str]) -> str | None:
    text = " ".join(names).lower()
    for group, words in KEYWORDS:
        if any(re.search(r"(?<![a-z])" + re.escape(word), text) for word in words):
            return group
    return None


def classify(atc: str | None, names: list[str]) -> str | None:
    """Price group for a product, or None when it is not one of our vaccines."""
    atc = (atc or "").strip().upper()
    if atc and not atc.startswith("J07"):
        return None
    matches = [prefix for prefix in ATC_RULES if atc.startswith(prefix)]
    if matches:
        return ATC_RULES[max(matches, key=len)]
    # No ATC, an incomplete one (e.g. "J07B") or one that is not specific enough
    if not atc or len(atc) < 7 or atc.startswith(AMBIGUOUS_PREFIXES):
        return _by_keyword(names)
    return None
