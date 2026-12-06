"""Monthly job: BAG Spezialitätenliste (FHIR export) -> UI/vaccine-prices.json.

Steps: find the current release -> stop if it is already published -> download -> check HTTP
status, size and that every line is valid JSON -> SHA-256 -> keep the vaccine packs (ATC J07)
-> map them to our price groups -> safety checks against the published file -> publish
(atomically, the old file is archived) or keep the old file and raise an alert.

Only product and price data is read or written. Nothing about patients.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from . import fhir
from .mapping import GROUPS, classify

ROOT = Path(__file__).resolve().parent.parent
CONFIG = Path(__file__).resolve().parent / "config.json"
SCHEMA_VERSION = 1
USER_AGENT = "bag-price-job/1.0"

# Exit codes
OK, FAILED, BLOCKED, REVIEW = 0, 1, 2, 3


class JobError(Exception):
    """Download or source problem: nothing is published."""


def load_config(path: str | os.PathLike | None = None) -> dict:
    with open(path or CONFIG, encoding="utf-8") as file:
        return json.load(file)


def _path(cfg: dict, key: str) -> Path:
    p = Path(cfg["paths"][key])
    return p if p.is_absolute() else ROOT / p


def _now(cfg: dict) -> datetime:
    try:
        from zoneinfo import ZoneInfo
        return datetime.now(ZoneInfo(cfg["schedule"]["timezone"]))
    except Exception:   # no tz database (Windows without the tzdata package): host time
        return datetime.now().astimezone()


# --- Schedule ---------------------------------------------------------------------------------

def _easter(year: int) -> date:
    """Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7   # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def holidays(year: int) -> set[date]:
    """Public holidays in the canton of Zurich (where the job runs)."""
    easter = _easter(year)
    fixed = {(1, 1), (1, 2), (5, 1), (8, 1), (12, 25), (12, 26)}
    moving = {easter - timedelta(days=2), easter + timedelta(days=1),
              easter + timedelta(days=39), easter + timedelta(days=50)}
    return {date(year, m, d) for m, d in fixed} | moving


def working_day(year: int, month: int, n: int) -> date:
    """The n-th working day (Mon-Fri, no holiday) of a month."""
    day, off = date(year, month, 1), holidays(year)
    while True:
        if day.weekday() < 5 and day not in off:
            n -= 1
            if n == 0:
                return day
        day += timedelta(days=1)


def is_due(today: date, cfg: dict) -> bool:
    """From the configured working day until retryUntilDay. Daily runs in that window are cheap:
    a release that is already published is not downloaded again."""
    first = working_day(today.year, today.month, cfg["schedule"]["workingDayOfMonth"])
    return first <= today and today.day <= cfg["schedule"]["retryUntilDay"]


# --- Download ---------------------------------------------------------------------------------

def _get(url: str, timeout: float, headers: dict | None = None):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(request, timeout=timeout)   # noqa: S310 - fixed https URLs


def resolve_current(cfg: dict, get: Callable = _get) -> tuple[str, str]:
    """(file URL, release date YYYY-MM-DD) of the current SL publication, as BAG's own download
    page finds it. The API needs Accept-Language, otherwise it answers with empty fields."""
    src = cfg["source"]
    with get(src["resourcesUrl"], src["timeoutSeconds"], {"Accept-Language": src["language"],
                                                           "Accept": "application/json"}) as response:
        if response.status != 200:
            raise JobError(f"resources API answered HTTP {response.status}")
        info = json.loads(response.read())
    fhir_info = (info or {}).get("fhir") or {}
    file_url, updated = fhir_info.get("fileUrl"), fhir_info.get("lastUpdated")
    if not file_url or not updated:
        raise JobError("resources API gives no FHIR file: has BAG changed the download page?")
    return src["staticBaseUrl"] + file_url.lstrip("/"), release_from(file_url) or updated[:10]


def release_from(name: str) -> str | None:
    """foph-sl-publication-20261202-de.ndjson -> 2026-12-02"""
    m = re.search(r"(20\d{2})(\d{2})(\d{2})", Path(name).name)
    if not m:
        return None
    try:
        return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
    except ValueError:
        return None


def download(url: str, dest: Path, cfg: dict, get: Callable = _get) -> tuple[int, str]:
    """Saves the file, returns (bytes, sha256). Checks HTTP status and size."""
    src = cfg["source"]
    digest, size = hashlib.sha256(), 0
    with get(url, src["timeoutSeconds"]) as response, open(dest, "wb") as out:
        if response.status != 200:
            raise JobError(f"download answered HTTP {response.status}: {url}")
        expected = response.headers.get("Content-Length")
        while chunk := response.read(1 << 20):
            size += len(chunk)
            if size > src["maxBytes"]:
                raise JobError(f"file is larger than {src['maxBytes']} bytes: {url}")
            digest.update(chunk)
            out.write(chunk)
    if expected and int(expected) != size:
        raise JobError(f"download incomplete: {size} of {expected} bytes")
    if size < src["minBytes"]:
        raise JobError(f"file has only {size} bytes (expected at least {src['minBytes']})")
    return size, digest.hexdigest()


def sha256_of(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        while chunk := file.read(1 << 20):
            digest.update(chunk)
    return path.stat().st_size, digest.hexdigest()


# --- Build the output -------------------------------------------------------------------------

def _entry(p: fhir.Pack) -> dict:
    return {"name": p.name, "names": p.names, "pack": p.pack, "gtin": p.gtin, "atc": p.atc,
            "doses": p.doses, "partialPack": p.partial,
            "publicPriceCHF": round(p.public_price, 2),
            "exFactoryCHF": None if p.ex_factory is None else round(p.ex_factory, 2),
            "priceValidFrom": p.price_date,
            # SL status, dates, cost share, holder and limitation texts (fhir.reimbursement)
            "sl": p.sl}


def _order(e: dict):
    # Single-dose packs first (what one vaccination uses), then partial packs, then multi-packs
    return (e["doses"] != 1, e["partialPack"], e["name"].lower(), e["publicPriceCHF"])


def build(summary: fhir.FileSummary, *, release: str, url: str, sha256: str, size: int,
          downloaded_at: str, source_name: str) -> tuple[dict, list[dict], list[dict]]:
    """(vaccine-prices.json document, unmapped J07 products, packs left out for missing data)"""
    vaccines: dict[str, list[dict]] = {g: [] for g in GROUPS}
    unmapped, skipped = [], []
    for p in summary.vaccine_packs:
        group = classify(p.atc, list(p.names.values()))
        if group is None:
            unmapped.append({"atc": p.atc, "name": p.name, "pack": p.pack, "gtin": p.gtin})
        elif p.public_price is None:
            skipped.append({"group": group, "name": p.name, "pack": p.pack, "gtin": p.gtin,
                            "problems": p.problems})
        else:
            vaccines[group].append(_entry(p))
    for packs in vaccines.values():
        packs.sort(key=_order)
    doc = {
        "schemaVersion": SCHEMA_VERSION,
        "source": source_name,
        "sourceUrl": url,
        "releaseDate": release,
        "downloadedAt": downloaded_at,
        "sha256": sha256,
        "fileBytes": size,
        "j07Packs": len(summary.vaccine_packs),
        "vaccines": vaccines,
    }
    return doc, unmapped, skipped


# --- Safety checks ----------------------------------------------------------------------------

def structure_errors(summary: fhir.FileSummary, cfg: dict) -> list[str]:
    c, errors = cfg["checks"], []
    if summary.bundles < c["minBundles"]:
        errors.append(f"only {summary.bundles} products in the file (expected at least {c['minBundles']})")
    if summary.bundles and summary.profiled / summary.bundles < c["minProfiledShare"]:
        errors.append(f"only {summary.profiled} of {summary.bundles} Bundles carry the CH-EPL profile "
                      f"{fhir.BUNDLE_PROFILE}: the format may have changed")
    if not summary.vaccine_packs:
        errors.append("no vaccine packs (ATC J07) found: the format may have changed")
    else:
        priced = sum(p.public_price is not None for p in summary.vaccine_packs)
        if priced / len(summary.vaccine_packs) < c["minPricedVaccineShare"]:
            errors.append(f"only {priced} of {len(summary.vaccine_packs)} vaccine packs have a public "
                          "price: the price elements may have moved")
    return errors


def compare(doc: dict, previous: dict | None, cfg: dict) -> tuple[list[str], list[dict], list[str]]:
    """(errors, price changes for human review, warnings) of the new document vs the published one."""
    c, errors, review, warnings = cfg["checks"], [], [], []
    if sum(len(v) for v in doc["vaccines"].values()) == 0:
        errors.append("none of our vaccines has a priced product: an empty list is never published")
    if not previous:
        return errors, review, warnings
    old_count, new_count = previous.get("j07Packs") or 0, doc["j07Packs"]
    if old_count and abs(new_count - old_count) / old_count > c["maxPackCountChange"]:
        errors.append(f"number of J07 packs changed from {old_count} to {new_count} "
                      f"(more than ±{c['maxPackCountChange']:.0%})")
    old = {}
    for group, packs in previous.get("vaccines", {}).items():
        for e in packs:
            old[e.get("gtin") or f"{e['name']}|{e['pack']}"] = e
    for group, packs in doc["vaccines"].items():
        for e in packs:
            before = old.get(e["gtin"] or f"{e['name']}|{e['pack']}")
            if not before or not before.get("publicPriceCHF"):
                continue
            change = (e["publicPriceCHF"] - before["publicPriceCHF"]) / before["publicPriceCHF"]
            if abs(change) > c["maxPriceChange"]:
                review.append({"group": group, "name": e["name"], "pack": e["pack"], "gtin": e["gtin"],
                               "oldCHF": before["publicPriceCHF"], "newCHF": e["publicPriceCHF"],
                               "change": f"{change:+.1%}"})
        if previous.get("vaccines", {}).get(group) and not packs:
            warnings.append(f"{GROUPS[group]}: had SL products last month, none now (the app uses "
                            "the pharmacy's own price)")
    return errors, review, warnings


# --- Publish ----------------------------------------------------------------------------------

def read_json(path: Path) -> dict | None:
    try:
        with open(path, encoding="utf-8") as file:
            return json.load(file)
    except FileNotFoundError:
        return None


def write_json(path: Path, data: Any) -> None:
    """Atomic: readers see the old or the new file, never half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=1)
            file.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def publish(doc: dict, previous: dict | None, cfg: dict) -> None:
    if previous:
        archive = _path(cfg, "archive") / f"vaccine-prices-{previous.get('releaseDate', 'unknown')}.json"
        if not archive.exists():
            write_json(archive, previous)
    write_json(_path(cfg, "output"), doc)


# --- Run --------------------------------------------------------------------------------------

@dataclass
class Report:
    status: str = "started"        # published | up-to-date | not-due | blocked | review | failed
    code: int = OK
    startedAt: str = ""
    release: str | None = None
    sourceUrl: str | None = None
    sha256: str | None = None
    errors: list[str] = field(default_factory=list)
    review: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    unmapped: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def _alert(report: Report, cfg: dict) -> None:
    write_json(_path(cfg, "alert"), report.as_dict())
    url = cfg.get("alertWebhookUrl")
    if url:
        body = json.dumps({"text": f"BAG price job: {report.status}. " + "; ".join(
            report.errors or [f"{len(report.review)} price change(s) need review"])}).encode()
        try:
            request = urllib.request.Request(url, data=body, method="POST", headers={
                "Content-Type": "application/json", "User-Agent": USER_AGENT})
            urllib.request.urlopen(request, timeout=10).close()   # noqa: S310
        except Exception as exc:   # the alert file is still there
            report.warnings.append(f"webhook failed: {exc}")


def run(cfg: dict, *, file: str | None = None, release: str | None = None, force: bool = False,
        accept_price_changes: bool = False, if_due: bool = False, get: Callable = _get,
        log: Callable[[str], None] = print) -> Report:
    now = _now(cfg)
    report = Report(startedAt=now.isoformat(timespec="seconds"))
    if if_due and not is_due(now.date(), cfg):
        report.status = "not-due"
        log("Not a run day; nothing to do.")
        return report
    previous = read_json(_path(cfg, "output"))
    try:
        if file:
            url = Path(file).resolve().as_uri()
            release = release or release_from(file)
            if not release:
                raise JobError("give --release YYYY-MM-DD: the file name has no date")
        else:
            url, release = resolve_current(cfg, get)
        report.release, report.sourceUrl = release, url
        published = (previous or {}).get("releaseDate")
        if published and release < published:
            report.errors.append(f"release {release} is older than the published {published}")
            raise _Blocked()
        if published == release and not force:
            report.status = "up-to-date"
            log(f"Release {release} is already published.")
            _path(cfg, "alert").unlink(missing_ok=True)
            write_json(_path(cfg, "report"), report.as_dict())
            return report

        with tempfile.TemporaryDirectory(prefix="bag-sl-") as tmp:
            if file:
                path = Path(file)
                size, sha = sha256_of(path)
                if size < cfg["source"]["minBytes"]:
                    raise JobError(f"file has only {size} bytes")
            else:
                path = Path(tmp) / "sl.ndjson"
                log(f"Downloading {url} ...")
                size, sha = download(url, path, cfg, get)
            report.sha256 = sha
            try:
                summary = fhir.read_file(path)
            except fhir.StructureError as exc:
                report.errors.append(f"file structure: {exc}")
                raise _Blocked() from exc
        report.errors += structure_errors(summary, cfg)
        doc, report.unmapped, report.skipped = build(
            summary, release=release, url=url, sha256=sha, size=size,
            downloaded_at=now.isoformat(timespec="seconds"), source_name=cfg["source"]["name"])
        report.counts = {g: len(v) for g, v in doc["vaccines"].items()} | {"j07Packs": doc["j07Packs"]}
        errors, report.review, report.warnings = compare(doc, previous, cfg)
        report.errors += errors
        if report.errors:
            raise _Blocked()
        if report.review and not accept_price_changes:
            report.status, report.code = "review", REVIEW
            log(f"{len(report.review)} price change(s) over {cfg['checks']['maxPriceChange']:.0%}: "
                "not published. Check them, then run again with --accept-price-changes.")
            _alert(report, cfg)
        else:
            publish(doc, previous, cfg)
            report.status = "published"
            _path(cfg, "alert").unlink(missing_ok=True)
            log(f"Published release {release}: {sum(len(v) for v in doc['vaccines'].values())} packs "
                f"for {sum(bool(v) for v in doc['vaccines'].values())} of {len(GROUPS)} price groups.")
    except _Blocked:
        report.status, report.code = "blocked", BLOCKED
        log("Safety check failed, the previous price file stays:\n  " + "\n  ".join(report.errors))
        _alert(report, cfg)
    except (JobError, OSError, ValueError) as exc:
        report.status, report.code = "failed", FAILED
        report.errors.append(str(exc))
        log(f"Failed, the previous price file stays: {exc}")
        _alert(report, cfg)
    for item in report.unmapped:
        log(f"  J07 but not one of our vaccines: {item['atc']} {item['name']} {item['pack']}")
    for item in report.skipped:
        log(f"  left out ({', '.join(item['problems'])}): {item['name']} {item['pack']}")
    write_json(_path(cfg, "report"), report.as_dict())
    return report


class _Blocked(Exception):
    pass
