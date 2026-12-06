"""BAG price job: parsing the SL FHIR export, mapping, safety checks, publishing.

tests/data/sl_sample-20261202.ndjson has the structure of the real export with made-up products
and these edge cases: several packs, a changed price, a partial pack without GTIN, a missing
public price, an ATC that is not ours, a French-only name, an incomplete ATC, no ATC at all,
dT vs dTpa, and a product that is not a vaccine.
"""

import copy
import io
import json
import shutil
import tempfile
import unittest
from datetime import date
from pathlib import Path

from bag_prices import fhir, job
from bag_prices.mapping import GROUPS, classify

DATA = Path(__file__).resolve().parent / "data"
SAMPLE = DATA / "sl_sample-20261202.ndjson"
SCHEMA = Path(job.__file__).resolve().parent / "schema.json"


def config(tmp: Path) -> dict:
    cfg = job.load_config()
    cfg["paths"] = {"output": str(tmp / "UI" / "vaccine-prices.json"), "archive": str(tmp / "archive"),
                    "report": str(tmp / "last-run.json"), "alert": str(tmp / "ALERT.json")}
    cfg["source"]["minBytes"] = 100
    cfg["checks"]["minBundles"] = 5
    cfg["alertWebhookUrl"] = None
    return cfg


def packs_by_name():
    return {f"{p.name} | {p.pack}": p for p in fhir.read_file(SAMPLE).vaccine_packs}


class Parse(unittest.TestCase):
    def test_reads_every_line_and_keeps_vaccines(self):
        s = fhir.read_file(SAMPLE)
        self.assertEqual((s.bundles, s.profiled), (12, 12))
        self.assertEqual(len(s.vaccine_packs), 13)   # the painkiller is not a vaccine
        self.assertNotIn("Paracetamolum", " ".join(p.name for p in s.vaccine_packs))

    def test_several_packs_and_the_latest_price(self):
        p = packs_by_name()
        single = p["Grippovax Inj Susp 2026/2027 | Fertspr 0.5 ml"]
        self.assertEqual((single.gtin, single.public_price, single.ex_factory, single.price_date),
                         ("7680000000011", 26.85, 9.58, "2026-10-01"))
        self.assertEqual(single.names["fr"], "Grippovax susp inj 2026/2027")
        self.assertEqual(p["Grippovax Inj Susp 2026/2027 | 10 Fertspr 0.5 ml"].doses, 10)

    def test_partial_pack(self):
        part = packs_by_name()["Coronavax Inj Disp 30 mcg Fertspr | 1 Stk (Teilpackung)"]
        self.assertEqual((part.gtin, part.ex_factory, part.partial, part.doses), (None, None, True, 1))
        self.assertEqual(part.key, "Coronavax Inj Disp 30 mcg Fertspr|1 Stk (Teilpackung)")

    def test_missing_public_price(self):
        p = packs_by_name()["Zostervax Trockensub c Solv | Durchstf 0.5 ml"]
        self.assertIsNone(p.public_price)
        self.assertEqual(p.ex_factory, 137.71)
        self.assertIn("no public price", p.problems)

    def test_french_only_name(self):
        p = packs_by_name()["Pneumoprot-20 susp inj | ser pré 0.5 ml"]
        self.assertEqual(p.names, {"fr": "Pneumoprot-20 susp inj"})

    def test_doses_in_pack(self):
        for text, n in [("Fertspr 0.5 ml", 1), ("Fertspr 1 Dos", 1), ("10 Fertspr 0.25 ml", 10),
                        ("Durchstf 5 Stk", 5), ("10 x 0.5 ml", 10), ("Fertigspr 10 Stk", 10),
                        ("1 Stk (Teilpackung)", 1), ("Tb 1.5 ml", 1)]:
            self.assertEqual(fhir.doses_in(text), n, text)

    def test_invalid_json_line_stops_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.ndjson"
            bad.write_text(SAMPLE.read_text(encoding="utf-8") + '{"resourceType": "Bundle", "entr\n',
                           encoding="utf-8")
            with self.assertRaisesRegex(fhir.StructureError, "line 13 is not valid JSON"):
                fhir.read_file(bad)

    def test_not_a_bundle(self):
        with self.assertRaises(fhir.StructureError):
            fhir.parse_bundle({"resourceType": "Patient"})


class Reimbursement(unittest.TestCase):
    """SL status, dates and limitation texts, in the structure of the real export (release 2026-12-02)"""

    BUNDLE = {"resourceType": "Bundle", "entry": [{"resource": r} for r in [
        {"resourceType": "MedicinalProductDefinition", "id": "m1",
         "classification": [{"coding": [{"system": fhir.ATC_SYSTEM, "code": "J07BB02"}]}],
         "name": [{"productName": "Testgrip Inj Susp", "usage": [{"language": {"coding": [{"code": "de-CH"}]}}]}]},
        {"resourceType": "PackagedProductDefinition", "id": "p1", "description": "Testgrip Inj Susp Fertspr 0.5 ml",
         "packageFor": [{"reference": "CHIDMPMedicinalProductDefinition/m1"}]},
        {"resourceType": "RegulatedAuthorization", "id": "r1",
         "contained": [{"resourceType": "Organization", "id": "o", "name": "Test AG"}],
         "subject": [{"reference": "CHIDMPPackagedProductDefinition/p1"}],
         "type": {"coding": [{"code": fhir.REIMBURSEMENT_SL}]},
         "extension": [{"url": "http://fhir.ch/ig/ch-epl/StructureDefinition/reimbursementSL", "extension": [
             {"url": "FOPHDossierNumber", "valueIdentifier": {"value": "123"}},
             {"url": "status", "valueCodeableConcept": {"coding": [{"display": "Reimbursed"}]}},
             {"url": "listingPeriod", "valuePeriod": {"start": "2026-10-01", "end": "2027-12-31"}},
             {"url": "expiryDate", "valueDate": "2028-03-31"},
             {"url": "costShare", "valueInteger": 10},
             {"url": "http://fhir.ch/ig/ch-epl/StructureDefinition/productPrice", "extension": [
                 {"url": "type", "valueCodeableConcept": {"coding": [{"code": fhir.PRICE_RETAIL}]}},
                 {"url": "value", "valueMoney": {"value": 40.85, "currency": "CHF"}},
                 {"url": "changeDate", "valueDate": "2026-10-01"}]}]}],
         "indication": [{"extension": [{"url": "http://fhir.ch/ig/ch-epl/StructureDefinition/"
                                               "regulatedAuthorization-limitation", "extension": [
             {"url": "status", "valueCodeableConcept": {"coding": [{"display": "Limitation Reimbursed"}]}},
             {"url": "period", "valuePeriod": {"start": "2026-10-01", "end": "2027-12-31"}},
             {"url": "indicationCode", "valueString": "123.01"},
             {"url": "limitationIndication", "valueReference": {"reference": "ClinicalUseDefinition/TEST"}}]}]}]},
        {"resourceType": "ClinicalUseDefinition", "id": "TEST", "type": "indication",
         "indication": {"diseaseSymptomProcedure": {"concept": {"text": "Kostenübernahme für Personen ≥ 75 Jahre"}}}},
    ]]}

    def test_status_dates_and_limitation(self):
        [pack] = fhir.parse_bundle(self.BUNDLE)
        self.assertEqual(pack.public_price, 40.85)
        self.assertEqual(pack.sl["holder"], "Test AG")
        self.assertEqual(pack.sl["status"], "Reimbursed")
        self.assertEqual((pack.sl["listedFrom"], pack.sl["listedUntil"]), ("2026-10-01", "2027-12-31"))
        self.assertEqual(pack.sl["reimbursementUntil"], "2028-03-31")
        self.assertEqual(pack.sl["costSharePercent"], 10)
        [limitation] = pack.sl["limitations"]
        self.assertEqual(limitation["text"], "Kostenübernahme für Personen ≥ 75 Jahre")
        self.assertEqual(limitation["code"], "123.01")
        self.assertEqual(limitation["validUntil"], "2027-12-31")

    def test_no_sl_entry_no_sl_data(self):
        bundle = {"resourceType": "Bundle", "entry": self.BUNDLE["entry"][:2]}
        self.assertEqual(fhir.parse_bundle(bundle)[0].sl, {})


class Mapping(unittest.TestCase):
    def test_atc_rules(self):
        for atc, group in [("J07BB02", "influenza"), ("J07BN01", "covid19"), ("J07BX03", "covid19"),
                           ("J07BA01", "tbe"), ("J07BK03", "shingles"), ("J07AJ52", "dtpa"),
                           ("J07CA02", "dtpa"), ("J07CA01", "dt"), ("J07AM51", "dt"),
                           ("J07AL02", "pneumococcal"), ("J07AH08", "menacwy"), ("J07AH09", "menb"),
                           ("J07BX05", "rsv")]:
            self.assertEqual(classify(atc, ["x"]), group, atc)

    def test_unknown_and_not_vaccines(self):
        self.assertIsNone(classify("J07BC01", ["Hepatitis B"]))   # J07 but not ours
        self.assertIsNone(classify("J07CA09", ["Hexa"]))          # infant combination
        self.assertIsNone(classify("N02BE01", ["Grippe Tabletten"]))   # never by keyword

    def test_keyword_fallback_only_when_atc_is_unclear(self):
        self.assertEqual(classify("J07AH", ["Meningokokken-ACWY-Konjugat"]), "menacwy")
        self.assertEqual(classify(None, ["Meningokokken B Inj Susp"]), "menb")
        self.assertEqual(classify("J07BX", ["COVID-19 vaccine"]), "covid19")
        self.assertEqual(classify("J07A", ["vaccin contre le zona"]), "shingles")

    def test_brand_neutral_fallback(self):
        # Only generic words count: a brand name alone never decides, known brand or not.
        # Such products are logged as unmapped for a person to look at
        for name in ("Menveo", "Bexsero", "Shingrix", "Comirnaty", "Arexvy", "Fluarix", "Prevenar"):
            self.assertIsNone(classify("J07AH" if name in ("Menveo", "Bexsero") else None, [name]), name)
        self.assertIsNone(classify("J07BX01", ["Pocken"]))
        self.assertIsNone(classify("J07BC02", ["Grippe"]))   # clear ATC, not ours: no keyword


def build(path=SAMPLE):
    return job.build(fhir.read_file(path), release="2026-12-02", url="file:///x", sha256="0" * 64,
                     size=1, downloaded_at="2026-12-05T06:00:00+01:00", source_name="BAG Spezialitätenliste")


class Build(unittest.TestCase):
    def test_groups_order_and_logs(self):
        doc, unmapped, skipped = build()
        self.assertEqual(list(doc["vaccines"]), list(GROUPS))
        self.assertEqual([e["pack"] for e in doc["vaccines"]["influenza"]], ["Fertspr 0.5 ml", "10 Fertspr 0.5 ml"])
        self.assertEqual([e["partialPack"] for e in doc["vaccines"]["covid19"]], [False, True])
        self.assertEqual(doc["vaccines"]["shingles"], [])   # its only pack has no public price
        self.assertEqual([s["name"] for s in skipped], ["Zostervax Trockensub c Solv"])
        self.assertEqual([u["atc"] for u in unmapped], ["J07BC01"])
        self.assertEqual(doc["vaccines"]["menacwy"][0]["name"], "Meningokokken-ACWY-Konjugat Trockensub c Solv")
        self.assertEqual(doc["vaccines"]["menb"][0]["atc"], None)
        self.assertEqual(doc["vaccines"]["dt"][0]["name"], "Tetadip Polio Inj Susp")
        self.assertEqual(doc["vaccines"]["pneumococcal"][0]["name"], "Pneumoprot-20 susp inj")
        self.assertEqual(doc["j07Packs"], 13)

    def test_matches_the_schema(self):
        schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        doc, _, _ = build()
        self.assertEqual(set(schema["required"]), set(doc))
        self.assertEqual(set(schema["properties"]["vaccines"]["required"]), set(doc["vaccines"]))
        required = set(schema["$defs"]["pack"]["required"])
        known = set(schema["$defs"]["pack"]["properties"])
        for packs in doc["vaccines"].values():
            for e in packs:
                self.assertTrue(required <= set(e) <= known, set(e) ^ known)
                self.assertIsInstance(e["publicPriceCHF"], float)


class Checks(unittest.TestCase):
    def setUp(self):
        self.cfg = config(Path(tempfile.gettempdir()))
        self.doc, _, _ = build()

    def test_first_run_has_nothing_to_compare(self):
        self.assertEqual(job.compare(self.doc, None, self.cfg), ([], [], []))

    def test_pack_count_more_than_30_percent(self):
        previous = dict(self.doc, j07Packs=20)
        errors, _, _ = job.compare(self.doc, previous, self.cfg)
        self.assertTrue(any("J07 packs changed from 20 to 13" in e for e in errors), errors)
        self.assertEqual(job.compare(self.doc, dict(self.doc, j07Packs=17), self.cfg)[0], [])

    def test_price_change_over_20_percent_needs_review(self):
        previous = copy.deepcopy(self.doc)
        previous["vaccines"]["influenza"][0]["publicPriceCHF"] = 20.00   # now 26.85: +34 %
        previous["vaccines"]["tbe"][0]["publicPriceCHF"] = 40.00         # now 45.80: +14.5 %, fine
        _, review, _ = job.compare(self.doc, previous, self.cfg)
        self.assertEqual([(r["gtin"], r["change"]) for r in review], [("7680000000011", "+34.3%")])

    def test_partial_pack_compared_by_name_and_pack(self):
        previous = copy.deepcopy(self.doc)
        previous["vaccines"]["covid19"][1]["publicPriceCHF"] = 50.00
        _, review, _ = job.compare(self.doc, previous, self.cfg)
        self.assertEqual([(r["gtin"], r["pack"]) for r in review], [(None, "1 Stk (Teilpackung)")])

    def test_never_publish_an_empty_list(self):
        empty = dict(self.doc, vaccines={g: [] for g in GROUPS})
        errors, _, _ = job.compare(empty, None, self.cfg)
        self.assertTrue(any("empty list is never published" in e for e in errors))

    def test_group_that_lost_its_products_is_a_warning(self):
        previous = copy.deepcopy(self.doc)
        previous["vaccines"]["shingles"] = copy.deepcopy(self.doc["vaccines"]["rsv"])
        _, _, warnings = job.compare(self.doc, previous, self.cfg)
        self.assertTrue(any(w.startswith("Herpes zoster") for w in warnings))

    def test_structure(self):
        s = fhir.read_file(SAMPLE)
        self.assertEqual(job.structure_errors(s, self.cfg), [])
        unprofiled = fhir.FileSummary(s.bundles, 0, s.packs, s.vaccine_packs)
        self.assertTrue(job.structure_errors(unprofiled, self.cfg))
        self.assertTrue(job.structure_errors(fhir.FileSummary(s.bundles, s.profiled, s.packs, []), self.cfg))
        unpriced = copy.deepcopy(s.vaccine_packs)
        for p in unpriced[:5]:
            p.public_price = None
        self.assertTrue(any("public price" in e for e in job.structure_errors(
            fhir.FileSummary(s.bundles, s.profiled, s.packs, unpriced), self.cfg)))


class Schedule(unittest.TestCase):
    def test_second_working_day(self):
        self.assertEqual(job.working_day(2026, 12, 2), date(2026, 12, 2))   # Tue 1st, Wed 2nd
        self.assertEqual(job.working_day(2027, 1, 2), date(2027, 1, 5))    # 1./2. Jan holidays, weekend
        self.assertEqual(job.working_day(2026, 8, 2), date(2026, 8, 4))    # Sat 1 Aug
        self.assertEqual(job.working_day(2027, 3, 2), date(2027, 3, 2))
        for year, easter in [(2024, date(2024, 3, 31)), (2026, date(2026, 4, 5)), (2027, date(2027, 3, 28)),
                             (2038, date(2038, 4, 25))]:
            self.assertEqual(job._easter(year), easter)
        self.assertEqual(job.working_day(2027, 3, 21), date(2027, 3, 31))   # Good Friday 26 March
        self.assertEqual(job.working_day(2027, 3, 1), date(2027, 3, 1))

    def test_due_window(self):
        cfg = job.load_config()
        self.assertFalse(job.is_due(date(2026, 12, 1), cfg))
        self.assertTrue(job.is_due(date(2026, 12, 2), cfg))
        self.assertTrue(job.is_due(date(2026, 12, 10), cfg))
        self.assertFalse(job.is_due(date(2026, 12, 11), cfg))


class FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, status=200, length=None):
        super().__init__(body)
        self.status = status
        self.headers = {"Content-Length": str(len(body) if length is None else length)}


class Download(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cfg = config(self.tmp)

    def test_resolves_the_current_file(self):
        seen = {}

        def get(url, timeout, headers=None):
            seen.update(url=url, headers=headers)
            return FakeResponse(json.dumps({"fhir": {
                "fileUrl": "sl/publication/fhir/foph-sl-publication-20261202-de.ndjson",
                "lastUpdated": "2026-12-02"}}).encode())
        url, release = job.resolve_current(self.cfg, get)
        self.assertEqual(url, "https://epl.bag.admin.ch/static/sl/publication/fhir/foph-sl-publication-20261202-de.ndjson")
        self.assertEqual(release, "2026-12-02")
        self.assertEqual(seen["headers"]["Accept-Language"], "de")

    def test_empty_answer_without_language(self):
        def get(url, timeout, headers=None):
            return FakeResponse(b'{"fhir": {"fileUrl": null, "lastUpdated": null}}')
        with self.assertRaises(job.JobError):
            job.resolve_current(self.cfg, get)

    def test_size_status_and_hash(self):
        body = SAMPLE.read_bytes()
        size, sha = job.download("u", self.tmp / "f", self.cfg, lambda u, t: FakeResponse(body))
        self.assertEqual((size, sha), job.sha256_of(SAMPLE))
        for response in (FakeResponse(body, status=500), FakeResponse(body, length=len(body) + 1),
                         FakeResponse(b"{}")):
            with self.assertRaises(job.JobError):
                job.download("u", self.tmp / "f", self.cfg, lambda u, t, r=response: r)


class Run(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.cfg = config(self.tmp)
        self.out = Path(self.cfg["paths"]["output"])
        self.alert = Path(self.cfg["paths"]["alert"])

    def run_job(self, **kw):
        kw.setdefault("file", str(SAMPLE))
        return job.run(self.cfg, log=lambda _: None, **kw)

    def test_publish_then_same_release_is_no_update(self):
        report = self.run_job()
        self.assertEqual((report.status, report.code, report.release), ("published", 0, "2026-12-02"))
        doc = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(doc["sha256"], job.sha256_of(SAMPLE)[1])
        self.assertEqual(doc["source"], "BAG Spezialitätenliste")
        self.assertEqual(self.run_job().status, "up-to-date")
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8")), doc)   # untouched
        self.assertEqual(report.unmapped[0]["atc"], "J07BC01")
        self.assertTrue(Path(self.cfg["paths"]["report"]).exists())

    def test_older_release_is_blocked(self):
        self.run_job()
        older = self.tmp / "sl-20261101.ndjson"
        shutil.copy(SAMPLE, older)
        report = self.run_job(file=str(older))
        self.assertEqual((report.status, report.code), ("blocked", job.BLOCKED))
        self.assertTrue(self.alert.exists())

    def newer(self, edit):
        lines = SAMPLE.read_text(encoding="utf-8").splitlines()
        text = edit("\n".join(lines) + "\n")
        path = self.tmp / "sl-20270104.ndjson"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_failed_check_keeps_the_old_file_and_alerts(self):
        self.run_job()
        before = self.out.read_bytes()
        broken = self.newer(lambda t: t + "not json\n")
        report = self.run_job(file=broken)
        self.assertEqual(report.code, job.BLOCKED)
        self.assertEqual(self.out.read_bytes(), before)
        self.assertIn("not valid JSON", json.loads(self.alert.read_text(encoding="utf-8"))["errors"][0])

    def test_price_jump_waits_for_review(self):
        self.run_job()
        before = self.out.read_bytes()
        jump = self.newer(lambda t: t.replace('"value": 26.85', '"value": 39.9'))
        report = self.run_job(file=jump)
        self.assertEqual((report.status, report.code), ("review", job.REVIEW))
        self.assertEqual(report.review[0]["newCHF"], 39.9)
        self.assertEqual(self.out.read_bytes(), before)
        self.assertTrue(self.alert.exists())
        report = self.run_job(file=jump, accept_price_changes=True)
        self.assertEqual(report.status, "published")
        self.assertFalse(self.alert.exists())
        self.assertEqual(json.loads(self.out.read_text(encoding="utf-8"))["releaseDate"], "2027-01-04")
        archived = Path(self.cfg["paths"]["archive"]) / "vaccine-prices-2026-12-02.json"
        self.assertEqual(json.loads(archived.read_text(encoding="utf-8"))["releaseDate"], "2026-12-02")

    def test_file_without_date_needs_release(self):
        nodate = self.tmp / "sl.ndjson"
        shutil.copy(SAMPLE, nodate)
        self.assertEqual(self.run_job(file=str(nodate)).code, job.FAILED)
        self.assertEqual(self.run_job(file=str(nodate), release="2026-12-02").status, "published")

    def test_not_due(self):
        self.cfg["schedule"]["retryUntilDay"] = 0
        self.assertEqual(self.run_job(if_due=True).status, "not-due")
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
