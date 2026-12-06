"""Neutrality guard (requirement R7, never-list in GSK_Case.md section 8).

The explainer must not name or promote a vaccine product. Patient wording only
ever uses generic disease names, and this guard fails the build/render if any
known Swiss vaccine brand or promotional wording slips in (for example via a
source title or an edited template).

The brand list is a blocklist for checking only; it is never shown.
"""

from __future__ import annotations

import re

BRAND_BLOCKLIST = (
    # influenza
    "Fluarix", "Influvac", "Vaxigrip", "Efluelda", "Fluad", "Flucelvax", "Flublok",
    # COVID-19
    "Comirnaty", "Spikevax", "Nuvaxovid",
    # TBE
    "Encepur", "FSME-Immun",
    # shingles
    "Shingrix", "Zostavax",
    # diphtheria / tetanus / pertussis
    "Boostrix", "Adacel", "Revaxis", "Td-pur", "Ditanrix",
    # pneumococcal
    "Prevenar", "Pneumovax", "Vaxneuvance", "Capvaxive",
    # RSV
    "Arexvy", "Abrysvo", "mResvia",
    # manufacturers
    "GSK", "GlaxoSmithKline", "Pfizer", "Moderna", "Sanofi", "MSD", "Merck",
    "Novavax", "Viatris", "Seqirus", "Bavarian Nordic",
)

PROMO_WORDS = (
    "best", "beste", "meilleur", "migliore", "number one", "nr. 1",
    "we recommend", "wir empfehlen", "nous recommandons", "raccomandiamo",
)


class NeutralityError(ValueError):
    pass


def _pattern(words: tuple[str, ...]) -> re.Pattern[str]:
    alt = "|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<![\w-])(?:{alt})(?![\w-])", re.IGNORECASE)


_BRANDS = _pattern(BRAND_BLOCKLIST)
_PROMO = _pattern(PROMO_WORDS)


def find_violations(text: str) -> list[str]:
    return sorted({m.group(0) for m in _BRANDS.finditer(text)} | {m.group(0) for m in _PROMO.finditer(text)})


def assert_neutral(text: str) -> None:
    hits = find_violations(text)
    if hits:
        raise NeutralityError(f"patient text is not neutral, found: {hits}")
