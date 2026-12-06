"""Which known brand a piece of text from a vaccination record names, allowing OCR errors.

The record itself is read by scanner/booklet_scanner.py (dates, vaccine per row, checks). This
only matches the vaccine name it read to a brand of the database, so the exact product is known
(Prevenar 13 or Prevenar 20, Boostrix with pertussis or Revaxis without).
"""
import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache

# Brands that are not in the database but used in Switzerland -> what they protect against
EXTRA_BRANDS = {"Capvaxive": "Pneumococcal", "Arexvy": "RSV", "Abrysvo": "RSV", "mResvia": "RSV"}


def plain(text):
    """Lower case, without accents: 'Röteln' -> 'roteln'"""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c))


def simple(text):
    return re.sub(r"[^a-z0-9]", "", plain(text))


@lru_cache(maxsize=8)
def _aliases(brands):
    """(spelling, brand, name to show) to look for: the full name, and its first word when every
    brand that starts with it protects against the same ('FSME-Immun' for 'FSME-Immun CC').
    Each also as OCR often reads it: 'rn' as 'm' ('Comimaty')"""
    names = dict(brands)
    out = [(simple(b), b, b) for b in names]
    first = {}
    for b in names:
        first.setdefault(simple(b.split()[0]), []).append(b)
    for word, family in first.items():
        if len(word) >= 6 and len({frozenset(names[b] or ()) for b in family}) == 1 \
                and all(simple(b) != word for b in family):
            out.append((word, min(family, key=len), min(family, key=len).split()[0]))
    out += [(a.replace("rn", "m"), b, shown) for a, b, shown in out if "rn" in a]
    return tuple(entry for entry in out if len(entry[0]) >= 4)


def _brand_key(brands):
    if isinstance(brands, dict):
        return tuple(sorted((b, frozenset(c or ())) for b, c in brands.items()))
    return tuple(sorted((b, frozenset()) for b in brands))


def find_brand(text, brands):
    """The brand a piece of text names, allowing OCR errors ('FSME-lmmun', 'Comimaty'), a cut
    name ('Vaxigrip') or the first word only ('Pneumovax23'). The longest wins: 'Boostrix Polio'
    before 'Boostrix'. None if none or unclear"""
    return find_brand_name(text, brands)[0]


def find_brand_name(text, brands):
    """(brand, name to show): the name is the brand's first word when only that was read
    ('Comirnaty' for 'Comirnaty LP.8', not the database's 'Comirnaty Omicron XBB.1.5')"""
    wanted = simple(text)
    if len(wanted) < 4:
        return None, None
    tokens = [simple(t) for t in re.split(r"[\s(]+", plain(text))]
    best, best_score, best_shown = None, 0.0, None
    for alias, brand, shown in _aliases(_brand_key(brands)):
        if alias in wanted:
            score = 3 + len(alias) / 100
        elif any(len(t) >= 6 and len(t) >= 0.6 * len(alias) and alias.startswith(t) for t in tokens):
            score = 2 + len(alias) / 1000
        elif len(alias) >= 6:
            size = len(alias)
            windows = [wanted[i:i + size] for i in range(max(1, len(wanted) - size + 1))]
            # quick_ratio() is an upper bound of ratio() and much cheaper: windows that cannot
            # reach the threshold are skipped (same result, a fraction of the time)
            matcher, score = SequenceMatcher(None, autojunk=False), 0.0
            matcher.set_seq2(alias)
            for w in windows:
                matcher.set_seq1(w)
                if matcher.quick_ratio() >= 0.84:
                    score = max(score, matcher.ratio())
            if score < 0.84:
                continue
        else:
            continue
        if score > best_score or (score == best_score and best and len(brand) < len(best)):
            best, best_score, best_shown = brand, score, shown
    return best, best_shown
