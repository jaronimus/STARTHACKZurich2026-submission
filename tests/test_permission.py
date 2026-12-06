"""May this pharmacy vaccinate? Cantonal and federal (D03) permission rules."""

import csv
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "Core"))

import VaccineTree as tree  # noqa: E402

TODAY = date(2027, 1, 15)
DTP = "Diphtheria-tetanus-pertussis booster (± polio)"
# Fictional person: every group answered 'no'
NO = {"Pregnant or gave birth in the last 4 weeks": False, "Immunodeficiency": False,
      "Not healthy": False, "Particular vaccination risk": False, "Contraindication": False,
      "Autoimmune disease": False, "Regular contact with infants under 6 months": False}
# Complete basic immunisation, last dT dose at age 15: dTpa booster due at 25
BORN_2001 = date(2001, 6, 1)
DT_COMPLETE = [(date(2002, 1, 1), None), (date(2002, 3, 1), None), (date(2002, 12, 1), None),
               (date(2007, 1, 1), None), (date(2016, 1, 1), None)]


def answers(canton, vaccine, birth_date, doses, groups=NO):
    return {a["component"]: a for a in
            tree.check_vaccine(canton, vaccine, birth_date, groups, doses, TODAY)}


class Permission(unittest.TestCase):
    def test_dtpa_booster_is_a_follow_up_dose(self):
        # No pertussis dose on record, but the dTpa at 25 is a booster (plan p. 14)
        for canton in ("VD", "GR"):
            with self.subTest(canton=canton):
                result = answers(canton, DTP, BORN_2001,
                                 {"Diphtheria-tetanus": DT_COMPLETE, "Pertussis": []})
                for component in ("Diphtheria-tetanus", "Pertussis"):
                    self.assertEqual(result[component]["status"], "BOOSTER_DUE")
                    self.assertEqual(result[component]["pharmacy_allowed"], "YES")

    def test_first_dose_still_needs_a_doctor_where_only_follow_ups_are_allowed(self):
        result = answers("VD", "Herpes zoster (shingles)", date(1956, 1, 1),
                         {"Herpes zoster (shingles)": []})
        answer = result["Herpes zoster (shingles)"]
        self.assertEqual(answer["pharmacy_allowed"], "NO_DOCTOR_NEEDED")
        self.assertIn("The canton only allows follow-up doses", answer["doctor_reasons"])

    def test_other_cantons_where_a_first_dose_is_allowed(self):
        result = answers("VD", "Herpes zoster (shingles)", date(1956, 1, 1),
                         {"Herpes zoster (shingles)": []})
        elsewhere = result["Herpes zoster (shingles)"]["other_cantons"]
        codes = [c["canton"] for c in elsewhere]
        self.assertNotIn("VD", codes)
        self.assertIn("ZH", codes)
        for other in elsewhere:   # each one really allows it
            answer = answers(other["canton"], "Herpes zoster (shingles)", date(1956, 1, 1),
                             {"Herpes zoster (shingles)": []})["Herpes zoster (shingles)"]
            self.assertEqual(answer["pharmacy_allowed"], other["allowed"])

    def test_patient_sheet_names_the_other_cantons(self):
        sys.path.insert(0, str(ROOT))
        from patient_explainer.explainer import explain, load_locale
        person = tree.check_person("VD", date(1956, 1, 1), NO, {"Herpes zoster (shingles)": []},
                                   vaccines=["Herpes zoster (shingles)"], today=TODAY)
        self.assertIn("ZH", person["patient"]["results"][0]["other_cantons"])
        for lang, zurich in (("de", "Zürich"), ("fr", "Zurich"), ("it", "Zurigo")):
            with self.subTest(lang=lang):
                item = explain(person["patient"], lang).items()[0]
                self.assertEqual(item.category, "doctor")
                self.assertIn(zurich, item.elsewhere_text)
                self.assertNotIn("Vaud", item.elsewhere_text)
                prefix = load_locale(lang)["where_OTHER_CANTONS"].split("{")[0]
                self.assertTrue(item.elsewhere_text.startswith(prefix))

    def test_no_other_canton_when_a_doctor_is_needed_everywhere(self):
        answer = answers("ZH", "Influenza", date(1956, 1, 1), {"Influenza": None})["Influenza"]
        self.assertEqual(answer["other_cantons"], [])

    def test_other_cantons_only_when_a_doctor_is_needed(self):
        answer = answers("ZH", "Influenza", date(1956, 1, 1), {"Influenza": []})["Influenza"]
        self.assertEqual(answer["pharmacy_allowed"], "YES")
        self.assertIsNone(answer["other_cantons"])

    def test_catch_up_with_polio_not_allowed_in_canton(self):
        # 2 dT doses: catch-up with dT-IPV (Table 4); FR, GL and VD do not allow IPV
        doses = {"Diphtheria-tetanus": DT_COMPLETE[:2], "Pertussis": []}
        for canton, polio in (("VD", True), ("FR", True), ("ZH", False)):
            with self.subTest(canton=canton):
                answer = answers(canton, DTP, BORN_2001, doses)["Diphtheria-tetanus"]
                self.assertEqual(answer["pharmacy_allowed"], "NO_DOCTOR_NEEDED")
                self.assertIn("Catch-up of the primary immunisation against diphtheria, "
                              "tetanus or polio", answer["doctor_reasons"])
                self.assertEqual("Polio (IPV) is not on the cantonal list"
                                 in answer["doctor_reasons"], polio)

    def test_unknown_status_needs_a_doctor_for_every_vaccine(self):
        # D03 names no exception, so influenza is included
        answer = answers("ZH", "Influenza", date(1956, 1, 1), {"Influenza": None})["Influenza"]
        self.assertEqual(answer["pharmacy_allowed"], "NO_DOCTOR_NEEDED")
        self.assertIn("Unknown vaccination status", answer["doctor_reasons"])

    def test_departmental_permit_is_noted(self):
        doses = {"Influenza": []}
        tg = answers("TG", "Influenza", date(1956, 1, 1), doses)["Influenza"]
        zh = answers("ZH", "Influenza", date(1956, 1, 1), doses)["Influenza"]
        note = "The pharmacy needs a permit from the cantonal department"
        self.assertIn(note, tg["notes"])
        self.assertNotIn(note, zh["notes"])

    def test_pre_2027_cantonal_payment_texts_are_ignored(self):
        # Only the 2027 rules apply: the KLV decides payment, GE's and TI's older texts are not shown
        doses = {"Influenza": []}
        for canton in ("GE", "TI", "ZH"):
            with self.subTest(canton=canton):
                answer = answers(canton, "Influenza", date(1956, 1, 1), doses)["Influenza"]
                self.assertFalse(any("Canton: If the vaccine is reimbursed" in c or "paid by patient" in c
                                     for c in answer["conflicts"]), answer["conflicts"])
                self.assertEqual(answer["pharmacy_allowed"], "YES")

    def test_new_engine_texts_are_translated(self):
        with (ROOT / "UI" / "translations.csv").open(encoding="utf-8-sig", newline="") as file:
            texts = {row["text"]: row for row in csv.DictReader(file)}
        doses = {"Influenza": [], "Diphtheria-tetanus": DT_COMPLETE[:1], "Pertussis": []}
        shown = set()
        for canton in ("GE", "TI", "TG", "VD", "FR", "GR"):
            for vaccine in ("Influenza", DTP):
                for answer in tree.check_vaccine(canton, vaccine, BORN_2001, NO, doses, TODAY):
                    shown.update(answer["doctor_reasons"] + answer["conflicts"] + answer["notes"])
        new = [text for text in shown
               if text.startswith(("Polio", "Canton: ", "The canton", "The pharmacy"))]
        self.assertGreaterEqual(len(new), 2)   # the pre-2027 payment conflicts are gone
        for text in new:
            with self.subTest(text=text):
                self.assertTrue(texts.get(text, {}).get("de"), text)
                self.assertTrue(texts[text].get("fr"), text)
                self.assertTrue(texts[text].get("it"), text)


if __name__ == "__main__":
    unittest.main()
