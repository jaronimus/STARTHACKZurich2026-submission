"""Allergies to vaccine ingredients (Unisanté composition table)."""

import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "Core"))

import QueryDatabase  # noqa: E402
import VaccineTree as tree  # noqa: E402

TODAY = date(2027, 1, 15)
# Fictional person: every group answered 'no'
NO = {"Pregnant or gave birth in the last 4 weeks": False, "Immunodeficiency": False,
      "Not healthy": False, "Particular vaccination risk": False, "Contraindication": False,
      "Autoimmune disease": False, "Regular contact with infants under 6 months": False}
ZOSTER = "Herpes zoster (shingles)"


def answer(vaccine, component, birth_date, doses, allergies, canton="ZH"):
    for a in tree.check_vaccine(canton, vaccine, birth_date, NO, doses, TODAY, allergies):
        if a["component"] == component:
            return a
    raise AssertionError(f"no answer for {component}")


class Database(unittest.TestCase):
    def test_every_product_has_its_source_ingredients(self):
        products = QueryDatabase.products_for_component("TBE (FSME)")
        names = {n for p in products for n in p["names"]}
        self.assertEqual(names, {"Encepur N", "Encepur N Enfants",
                                 "FSME-Immun CC", "FSME-Immun Junior"})
        for product in products:
            codes = {i["code"] for i in product["ingredients"]}
            self.assertTrue({"N", "EGG", "F", "ALU"} <= codes)

    def test_children_only_combinations_are_not_offered(self):
        products = QueryDatabase.products_for_component("Pertussis")
        names = {n for p in products for n in p["names"]}
        self.assertIn("Boostrix", names)
        self.assertNotIn("Infanrix Hexa", names)


class Allergies(unittest.TestCase):
    def test_no_product_left_needs_a_doctor_everywhere(self):
        # Both TBE products contain neomycin
        result = answer("TBE (FSME)", "TBE (FSME)", date(1987, 1, 1),
                        {"TBE (FSME)": []}, ["N"])
        self.assertEqual(result["pharmacy_allowed"], "NO_DOCTOR_NEEDED")
        self.assertIn(tree.ALLERGY_REASON, result["doctor_reasons"])
        self.assertEqual(result["other_cantons"], [])
        self.assertTrue(any(s["title"] == "Composition des vaccins" for s in result["sources"]))

    def test_other_product_still_allowed(self):
        # Zostavax contains neomycin, Shingrix does not
        result = answer(ZOSTER, ZOSTER, date(1956, 1, 1), {ZOSTER: []}, ["N"])
        self.assertEqual(result["pharmacy_allowed"], "YES")
        self.assertNotIn(tree.ALLERGY_REASON, result["doctor_reasons"])
        suitable = {n for p in result["products"] if p["suitable"] for n in p["names"]}
        self.assertEqual(suitable, {"Shingrix"})
        self.assertIn(tree.ALLERGY_NOTE, result["notes"])
        zostavax = next(p for p in result["products"] if "Zostavax" in p["names"])
        self.assertEqual(zostavax["allergens"], ["neomycin"])

    def test_not_asked_changes_nothing(self):
        before = answer(ZOSTER, ZOSTER, date(1956, 1, 1), {ZOSTER: []}, None)
        after = answer(ZOSTER, ZOSTER, date(1956, 1, 1), {ZOSTER: []}, [])
        self.assertEqual(before["pharmacy_allowed"], "YES")
        for key in ("pharmacy_allowed", "doctor_reasons", "notes", "other_cantons"):
            self.assertEqual(before[key], after[key])
        self.assertTrue(all(p["suitable"] is None for p in before["products"]))

    def test_vaccine_without_known_products_gets_a_note(self):
        result = answer("RSV", "RSV", date(1950, 1, 1), {"RSV": []}, ["N"])
        self.assertEqual(result["products"], [])
        if result["pharmacy_allowed"]:
            self.assertTrue(any("composition table lists no product" in n
                                for n in result["notes"]))

    def test_unknown_code_is_an_error(self):
        with self.assertRaises(ValueError):
            answer(ZOSTER, ZOSTER, date(1956, 1, 1), {ZOSTER: []}, ["neomycin"])


if __name__ == "__main__":
    unittest.main()
