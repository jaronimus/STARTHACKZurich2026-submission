"""Golden test: the test booklets (Booklets/B1-B11, R1-R2), as they really read (benchmarks/booklet_truth.py),
give the status per vaccine checked by hand against the Swiss vaccination plan. Also: polio, vaccines
given together, and the side effects / 'why' on the patient sheet. No OCR needed."""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in ("Core", "UI", "benchmarks", ""):
    sys.path.insert(0, str(ROOT / folder))

import server  # noqa: E402
import VaccineTree as tree  # noqa: E402
from booklet_truth import BOOKLETS, PRODUCT, REFERENCE_DATE  # noqa: E402
from patient_explainer import explain  # noqa: E402
from patient_explainer.explainer import load_locale  # noqa: E402
from patient_explainer.neutrality import assert_neutral  # noqa: E402

ENTRY_QUESTIONS = (tree.ASK_HISTORY, tree.ASK_DATE, tree.ASK_PRODUCT)
OK, BOOST, CATCH, MISSING = "UP_TO_DATE", "BOOSTER_DUE", "CATCH_UP_NEEDED", "INFO_MISSING"


def run(booklet, today=REFERENCE_DATE):
    """check_person on the true record, every health question answered 'no'"""
    doses = {c: [] for c in server.COMPONENTS}
    for day, kind, brand, _ in booklet["entries"]:
        for component in server.DOSE_TYPES.get(kind, []):
            doses[component].append((day, PRODUCT.get(brand)))
    groups = {}
    while True:
        result = tree.check_person(booklet["canton"], booklet["birth_date"], groups, doses,
                                   today=today, allergies=booklet["allergies"])
        open_ = [q for q in result["questions"] if q not in ENTRY_QUESTIONS and q not in groups]
        if not open_:
            return result
        groups.update({q: False for q in open_})


# Only the vaccines with something to do or a date; all others are UP_TO_DATE without a next date
EXPECTED = {
    "B1": {"Diphtheria-tetanus": (OK, date(2037, 5, 22)),        # dTpa at 25 -> 20 years
           "TBE (FSME)": (BOOST, date(2026, 11, 19))},            # 10 years after the 3rd dose
    "B2": {"COVID-19": (BOOST, date(2026, 10, 15)), "Influenza": (BOOST, date(2026, 10, 15)),
           "Diphtheria-tetanus": (MISSING, None),                 # '1977' has no day
           "Poliomyelitis": (CATCH, date(2026, 12, 5)),           # no polio dose at all
           "Herpes zoster (shingles)": (OK, date(2026, 12, 15)),  # 2nd dose 2 months after the 1st
           "Pneumococcal": (CATCH, date(2026, 12, 5)), "TBE (FSME)": (CATCH, date(2026, 12, 5))},
    "B3": {"COVID-19": (BOOST, date(2026, 10, 15)), "Influenza": (BOOST, date(2026, 10, 15)),
           "Diphtheria-tetanus": (MISSING, None),                 # '1968' has no day
           "Poliomyelitis": (CATCH, date(2026, 12, 5)),           # only 1 IPV dose (2010)
           "Pneumococcal": (CATCH, date(2014, 10, 9)),            # PCV 1 year after the PPV23 dose
           "RSV": (CATCH, date(2026, 12, 5)),                     # 75 or older
           "TBE (FSME)": (BOOST, date(2018, 5, 20))},
    "B4": {"Diphtheria-tetanus": (MISSING, None),                 # '1996' has no day
           "TBE (FSME)": (CATCH, date(2020, 10, 4))},             # 3rd dose missing
    "B5": {"Diphtheria-tetanus": (OK, date(2029, 6, 4)),          # dTpa at 11 -> 10 years (16-24)
           "Meningococci B": (CATCH, date(2026, 10, 12)),         # 2nd dose 1 month after the 1st
           "TBE (FSME)": (CATCH, date(2026, 12, 5))},
    "B7": {"COVID-19": (BOOST, date(2026, 10, 15)), "Influenza": (BOOST, date(2026, 10, 15)),
           "Diphtheria-tetanus": (MISSING, None),                 # '1966' has no day
           "Poliomyelitis": (CATCH, date(2026, 12, 5)),           # only 1 IPV dose (2014)
           "Pneumococcal": (CATCH, date(2026, 12, 5)),
           "RSV": (CATCH, date(2026, 12, 5))},                    # 75 or older; TI: no TBE risk area
    "B8": {"COVID-19": (BOOST, date(2026, 10, 15)), "Influenza": (BOOST, date(2026, 10, 15)),
           "Diphtheria-tetanus": (CATCH, date(2026, 12, 5)),      # only 2 doses (Td 1988, dTpa 2008)
           "Poliomyelitis": (CATCH, date(2026, 12, 5)),           # no polio dose at all
           "TBE (FSME)": (BOOST, date(2026, 3, 21))},             # 10 years after the 3rd dose
    "B9": {"Diphtheria-tetanus": (OK, date(2043, 6, 14)),         # dTpa at 30 -> 20 years
           "TBE (FSME)": (OK, date(2027, 3, 21))},
    "B10": {"COVID-19": (BOOST, date(2026, 10, 15)), "Influenza": (BOOST, date(2026, 10, 15)),
            "Diphtheria-tetanus": (MISSING, None),                # '1975' has no day
            "Poliomyelitis": (MISSING, None),                     # only the '1975' DiTe Polio
            "Herpes zoster (shingles)": (CATCH, date(2026, 12, 5)),
            "Pneumococcal": (CATCH, date(2026, 12, 5)),
            "TBE (FSME)": (OK, date(2031, 4, 22))},
    "B11": {"COVID-19": (BOOST, date(2026, 10, 15)), "Influenza": (BOOST, date(2026, 10, 15)),
            "Diphtheria-tetanus": (MISSING, None),                # '1975' has no day
            "Poliomyelitis": (CATCH, date(2026, 12, 5)),          # only 1 IPV dose (2019)
            "Pneumococcal": (BOOST, date(2017, 10, 15)),          # 1 year after PCV13 (after PPV23)
            "TBE (FSME)": (CATCH, date(2026, 12, 5))},            # RSV: Arexvy 2024
    "R1": {"Diphtheria-tetanus": (OK, date(2041, 5, 14)),         # dTpa at 25 -> 20 years
           "TBE (FSME)": (CATCH, date(2012, 2, 1))},              # 2 child doses: 3rd due (rule from 16)
    "R2": {"Diphtheria-tetanus": (BOOST, date(2020, 8, 22)),      # dTpa at 25 -> 20 years
           "TBE (FSME)": (OK, date(2027, 5, 3))},
}


class GoldenBooklets(unittest.TestCase):
    def test_status_per_vaccine(self):
        for key, booklet in BOOKLETS.items():
            answers = {a["component"]: (a["status"], a["next_dose_date"]) for a in run(booklet)["answers"]}
            expected = {c: EXPECTED[key].get(c, (OK, None)) for c in answers}
            with self.subTest(booklet=key):
                self.assertEqual(answers, expected)

    def test_polio_catch_up_needs_a_doctor(self):
        polio = next(a for a in run(BOOKLETS["B2"])["answers"] if a["component"] == "Poliomyelitis")
        self.assertEqual(polio["pharmacy_allowed"], "NO_DOCTOR_NEEDED")

    def test_polio_complete_with_five_doses(self):
        for key in ("B1", "B4", "B5"):
            polio = next(a for a in run(BOOKLETS[key])["answers"] if a["component"] == "Poliomyelitis")
            self.assertEqual(polio["calculation"][0][1], "POL-01", key)


class Together(unittest.TestCase):
    def test_none_when_at_most_one_due(self):
        self.assertIsNone(run(BOOKLETS["B1"])["together"])

    def test_non_live_vaccines_same_day(self):
        together = run(BOOKLETS["B2"])["together"]
        self.assertEqual(together["same_day"], "YES")
        self.assertEqual(together["rules"], ["CO-01"])
        self.assertEqual(together["unclear"], [])

    def test_rsv_only_covered_with_flu_and_covid(self):
        together = run(BOOKLETS["B3"])["together"]
        self.assertEqual(together["same_day"], "UNKNOWN")
        self.assertIn(["Pneumococcal", "RSV"], together["unclear"])
        self.assertNotIn(["Influenza", "RSV"], together["unclear"])
        self.assertIn("CO-04", together["rules"])
        self.assertIn("Swissmedicinfo", " ".join(s["title"] for s in together["sources"]))

    def test_shingles_with_flu(self):
        booklet = {"canton": "ZH", "birth_date": date(1955, 1, 1), "allergies": [], "entries": []}
        together = run(booklet, today=date(2026, 11, 1))["together"]
        self.assertIn("Herpes zoster (shingles)", together["components"])
        self.assertIn("CO-03", together["rules"])


class ServerPolio(unittest.TestCase):
    def test_polio_dose_types(self):
        self.assertEqual(server.DOSE_TYPES["Diphtheria-tetanus-polio (dT-IPV)"],
                         ["Diphtheria-tetanus", "Poliomyelitis"])
        self.assertIn("Poliomyelitis", server.DOSE_TYPES["Diphtheria-tetanus-pertussis-polio (dTpa-IPV)"])

    def test_meningococcal_names(self):
        known = server.brands()
        item = {"vaccine": "other", "name": "Mencevax ACWY", "name_read": "Mencevax ACWY", "brand": None}
        self.assertEqual(server.dose_type(item, known)[0], "Meningococci A, C, W, Y")


class PatientSheet(unittest.TestCase):
    def result(self, **kw):
        base = dict(vaccine="shingles", status="CATCH_UP_NEEDED", pharmacy_allowed="YES",
                    insurance="COVERED", next_dose_date="2026-12-05", recommended_because="age",
                    sources=[{"id": "D01", "doc": "Schweizerischer Impfplan", "version": "2026"}])
        base.update(kw)
        return base

    def test_why_and_side_effects_in_every_language(self):
        for lang in ("de", "fr", "en", "it"):
            it = explain([self.result()], lang, REFERENCE_DATE).items()[0]
            self.assertEqual(it.why_text, load_locale(lang)["why_age"])
            self.assertIn("83", it.side_effects_text)
            assert_neutral(it.side_effects_text)

    def test_no_side_effects_when_nothing_is_due(self):
        it = explain([self.result(status="UP_TO_DATE", next_dose_date=None, recommended_because=None)],
                     "de", REFERENCE_DATE).items()[0]
        self.assertIsNone(it.side_effects_text)
        self.assertIsNone(it.why_text)

    def test_infovac_is_a_source(self):
        e = explain([self.result()], "fr", REFERENCE_DATE)
        self.assertTrue(any("infovac.ch" in s for s in e.sources))


if __name__ == "__main__":
    unittest.main()
