"""The core's output must be accepted by the patient explainer as it is."""

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Core"))

import QueryDatabase  # noqa: E402
import VaccineTree as tree  # noqa: E402
from patient_explainer import explain  # noqa: E402
from patient_explainer.explainer import LANGS, load_vaccines  # noqa: E402

TODAY = date(2027, 1, 15)
COMPONENTS = [row["component"] for row in
              QueryDatabase.query("SELECT DISTINCT component FROM schedule_rules")]
CANTONS = [row["code"] for row in QueryDatabase.query("SELECT code FROM cantons")]

# Fictional persons: nothing known, a documented record, and a doctor case
PERSONS = {
    "unknown": dict(birth_date=date(1990, 3, 1), groups={}, doses={}),
    "senior": dict(
        birth_date=date(1956, 5, 1),
        groups={"Immunodeficiency": False, "Autoimmune disease": False, "Contraindication": False},
        doses={"TBE (FSME)": [(date(2015, 3, 1), None), (date(2015, 4, 1), None),
                              (date(2016, 1, 10), None)],
               "Influenza": [(date(2026, 11, 2), None)],
               "Herpes zoster (shingles)": []}),
    "pregnant": dict(birth_date=date(1995, 6, 1), groups={"Pregnant": True},
                     doses={name: [] for name in COMPONENTS}),
}


class CoreToExplainer(unittest.TestCase):
    def test_every_component_has_explainer_wording(self):
        registry = load_vaccines()
        for component in COMPONENTS:
            self.assertIn(tree.EXPLAINER_KEYS.get(component), registry, component)
            self.assertIn(component, tree.KLV_NAMES, component)

    def test_every_canton_and_person_explains_in_every_language(self):
        for canton in CANTONS:
            for name, person in PERSONS.items():
                with self.subTest(canton=canton, person=name):
                    result = tree.check_person(canton, today=TODAY, **person)
                    for lang in LANGS:
                        exp = explain(result["patient"], lang)
                        self.assertEqual(exp.issued, TODAY.isoformat())
                        self.assertEqual(len(exp.items()), len(result["answers"]))

    def test_doctor_case_is_shown_as_doctor(self):
        result = tree.check_person("ZH", today=TODAY, **PERSONS["pregnant"])
        exp = explain(result["patient"], "en")
        doctor = {it.vaccine for it in exp.items() if it.category == "doctor"}
        flagged = {r["vaccine"] for r in result["patient"]["results"] if r["doctor_needed_flags"]}
        self.assertTrue(flagged)
        self.assertLessEqual(flagged, doctor)

    def test_show_calculation_explains_the_date(self):
        # R3: at least two vaccines, each from the rule to the next date
        result = tree.check_person("ZH", today=TODAY, **PERSONS["senior"])
        explained = [a for a in result["answers"] if a["next_dose_date"]]
        self.assertGreaterEqual(len(explained), 2)
        for a in explained:
            labels = [label for label, _ in a["calculation"]]
            self.assertEqual(labels[:2], ["Rule", "Rule applies to"])
            self.assertEqual(a["calculation"][-1], ("Next dose", a["next_dose_date"]))

    def test_vaccinated_today_gives_the_next_date(self):
        senior = PERSONS["senior"]
        before = tree.check_person("ZH", today=TODAY, **senior)
        due = {a["component"] for a in before["answers"] if a["due"]}
        self.assertIn("TBE (FSME)", due)
        doses = {**senior["doses"], "TBE (FSME)": senior["doses"]["TBE (FSME)"] + [(TODAY, None)]}
        after = tree.check_person("ZH", today=TODAY, **{**senior, "doses": doses})
        tbe = next(a for a in after["answers"] if a["component"] == "TBE (FSME)")
        self.assertTrue(tbe["given_today"])
        self.assertEqual(tbe["status"], "UP_TO_DATE")
        self.assertEqual(tbe["next_dose_date"], date(2037, 1, 15))   # booster every 10 years

        exp = explain(after["patient"], "en")
        given = [it for it in exp.items() if it.category == "given"]
        self.assertEqual([it.vaccine for it in given], ["tbe"])
        self.assertIn("15.01.2037", given[0].next_text)
        self.assertEqual(exp.sections[0]["category"], "given")
        self.assertFalse(exp.warnings)

    def test_fields_are_carried_over_unchanged(self):
        result = tree.check_person("ZH", today=TODAY, **PERSONS["senior"])
        for answer, out in zip(result["answers"], result["patient"]["results"]):
            self.assertEqual(out["status"], answer["status"])
            self.assertEqual(out["due"], answer["due"])
            self.assertEqual(out["next_dose_date"],
                             answer["next_dose_date"] and answer["next_dose_date"].isoformat())
            self.assertIn(out["pharmacy_allowed"], ("YES", "NO_DOCTOR_NEEDED", "UNKNOWN"))
            self.assertTrue(out["sources"])


if __name__ == "__main__":
    unittest.main()
