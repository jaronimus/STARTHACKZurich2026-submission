"""Copilot (UI/copilot.py): eligibility, product comparison, SL reimbursement, and its use in the chat.

Runs on the real database, Data/product_information.json and UI/vaccine-prices.json. No network:
SL_AUTO_SYNC=0, and the language model is replaced by a script (see test_chat.py)."""

import json
import os
import sys
import unittest
from pathlib import Path

os.environ["SL_AUTO_SYNC"] = "0"
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "UI"))

import server  # noqa: E402
import chat  # noqa: E402
import copilot  # noqa: E402
from person_aliases import Aliases  # noqa: E402
from tests.test_chat import Script, call  # noqa: E402

FLU = "Influenza"
CHRONIC = "Chronic condition (influenza list)"
# Questions the rule engine asks before the pharmacy may give a flu vaccine in ZH
ANSWERED = {"Immunodeficiency": False, "Contraindication": False, "Autoimmune disease": False,
            "Pregnant or gave birth in the last 4 weeks": False}
# Risk factors of the Efluelda limitation and the BAG high-dose preference (Data/product_information.json)
NO_RISK = {g: False for g in ("Severe immunodeficiency", "After stem cell transplant",
                              "Transplant (waiting list or received)")}


def person(age, allergies=(), groups=None, record=True):
    return {"canton": "ZH", "birth_date": chat.birth_date_for(age).isoformat(), "has_record": record, "doses": [],
            "vaccines": [], "allergies": None if allergies is None else list(allergies),
            "groups": {**ANSWERED, **(groups or {})}}


def assess(p):
    return copilot.assess(p, FLU, server.check)


def row(result, name):
    return next(r for r in result["products"] if r["product"] == name)


class Eligibility(unittest.TestCase):
    def test_eligible_when_everything_is_known(self):
        result = assess(person(70, groups={CHRONIC: True}))
        self.assertEqual(result["eligibility"]["class"], copilot.ELIGIBLE, result["follow_up_questions"])
        self.assertEqual(result["follow_up_questions"], [])

    def test_missing_allergies_is_insufficient_and_asked(self):
        result = assess(person(70, allergies=None, groups={CHRONIC: True}))
        self.assertEqual(result["eligibility"]["class"], copilot.INSUFFICIENT)
        self.assertTrue(any("Allergies are not recorded" in q for q in result["follow_up_questions"]))

    def test_unanswered_question_of_the_engine_is_asked(self):
        p = person(70)
        del p["groups"]["Immunodeficiency"]
        result = assess(p)
        self.assertEqual(result["eligibility"]["class"], copilot.INSUFFICIENT)
        self.assertIn("Open question in the form: Immunodeficiency", result["follow_up_questions"])

    def test_allergy_to_some_products_is_a_precaution(self):
        # Neomycin: VaxigripTetra only (allergy database). Fluarix data is for an earlier formulation
        result = assess(person(70, allergies=["N"], groups={CHRONIC: True}))
        self.assertEqual(result["eligibility"]["class"], copilot.PRECAUTIONS)
        self.assertIn("Vaxigrip", result["products"]["unsuitable"])
        self.assertIn("Efluelda", result["products"]["suitable"])

    def test_no_composition_data_is_never_allergen_free(self):
        # Egg protein: every flu product of the allergy database. Influvac has no data there
        result = assess(person(76, allergies=["EGG"]))
        compared = result["_compare"]
        self.assertEqual(sorted(compared["unsuitable"]), ["Efluelda", "Fluarix", "Vaxigrip"])
        self.assertEqual(compared["verify"], ["Influvac"])
        self.assertIsNone(row(compared, "Influvac")["composition"])
        self.assertEqual(result["eligibility"]["class"], copilot.INSUFFICIENT)
        self.assertTrue(any("Influvac" in q for q in result["follow_up_questions"]))
        # The rule engine knows only the database's products: the conflict is shown
        self.assertTrue(result["conflicts"])

    def test_contraindicated_when_every_product_is_excluded(self):
        # Under 65: Efluelda by age; formaldehyde in the 3 others; and Influvac only to verify -> not every one
        result = assess(person(40, allergies=["F", "EGG"]))
        self.assertNotEqual(result["eligibility"]["class"], copilot.ELIGIBLE)
        compared = copilot.compare(person(40, allergies=["F"]), FLU, server.check, products=["Efluelda", "Fluarix"])
        self.assertEqual(sorted(compared["unsuitable"]), ["Efluelda", "Fluarix"])

    def test_dimensions_are_kept_apart(self):
        result = assess(person(70, groups={CHRONIC: True}))
        self.assertEqual(result["recommendation"][0]["component"], FLU)
        self.assertIn(result["pharmacy_permission"][0]["pharmacy_allowed"], ("YES", "NO_DOCTOR_NEEDED", "UNKNOWN"))
        self.assertIn("insurance_status", result["insurance_klv"][0])
        self.assertTrue(result["always_verify"])


class Products(unittest.TestCase):
    def test_age_approval_from_the_official_table(self):
        result = copilot.compare(person(40), FLU, server.check)
        efluelda = row(result, "Efluelda")
        self.assertEqual(efluelda["suitability"], copilot.UNSUITABLE)
        self.assertEqual(efluelda["facts"]["min_age_months"]["value"], "65 years")
        self.assertEqual(efluelda["facts"]["min_age_months"]["source"], "BAG-BULLETIN-2026-T10")
        self.assertTrue(any(d["topic"] == "Age eligibility" for d in result["key_differences"]))

    def test_every_fact_has_a_source_and_a_quote(self):
        info = json.loads(copilot.PRODUCT_INFO.read_text(encoding="utf-8"))
        for product in info["products"]:
            for name, fact in product["facts"].items():
                self.assertIn(fact["source"], info["sources"], (product["key"], name))
                self.assertTrue(fact.get("quote"), (product["key"], name))

    def test_unstated_facts_are_reported_not_invented(self):
        result = copilot.compare(None, FLU)
        for r in result["products"]:
            self.assertNotIn("adjuvanted", r["facts"])
            self.assertIn("Adjuvant", r["not_stated"])

    def test_high_dose_preference_only_when_its_criteria_are_met(self):
        cases = {75: True, 70: None, 60: False}
        for age, expected in cases.items():
            groups = {} if age == 70 else {CHRONIC: False, **NO_RISK}
            [pref] = copilot.compare(person(age, groups=groups), FLU, server.check)["preferences"]
            self.assertIs(pref["applies"], expected, age)
        result = copilot.compare(person(70, groups={CHRONIC: True}), FLU, server.check)
        self.assertEqual(result["recommendation"]["products"], ["Efluelda"])
        self.assertEqual(result["recommendation"]["source"]["url"], "https://www.bag.admin.ch/influenza")
        self.assertIsNone(copilot.compare(person(60), FLU, server.check)["recommendation"])

    def test_without_a_person_nothing_is_decided(self):
        result = copilot.compare(None, FLU)
        self.assertFalse(result["patient_specific"])
        self.assertTrue(all(r["suitability"] is None for r in result["products"]))

    def test_names_as_written(self):
        found = copilot.resolve_products(["Efluelda®", "fluarix tetra", "VaxigripTetra"], FLU)
        self.assertEqual([e["brand"] for e in found], ["Efluelda", "Fluarix", "Vaxigrip"])
        with self.assertRaises(ValueError):
            copilot.resolve_products(["Nonexistix"], FLU)


class Reimbursement(unittest.TestCase):
    def test_bulk_lookup_for_every_product(self):
        result = copilot.reimbursement(person(70), vaccine=FLU, check=server.check)
        self.assertEqual(sorted(p["product"] for p in result["products"]),
                         ["Efluelda", "Fluarix", "Influvac", "Vaxigrip"])
        for p in result["products"]:
            self.assertTrue(p["found"])
            self.assertIsInstance(p["single_dose_price_chf"], float)
            self.assertTrue(p["official_link"].startswith("https://sl.bag.admin.ch/sl?search="))
            pack = p["packs"][0]
            self.assertTrue(pack["sl_status"] and pack["listed_from"] and pack["price_valid_from"])
        self.assertEqual(result["source"]["release"], json.loads(copilot.PRICES.read_text(encoding="utf-8"))["releaseDate"])
        self.assertTrue(any("does not guarantee" in n for n in result["cost_notes"]))
        self.assertTrue(any("service fee" in n for n in result["cost_notes"]))

    def test_individual_lookup_with_link_and_limitation(self):
        [efluelda] = copilot.reimbursement(person(76), ["Efluelda"], check=server.check)["products"]
        self.assertEqual(efluelda["official_link"], "https://sl.bag.admin.ch/sl?search=Efluelda&page=1&size=25")
        [limitation] = [l for l in efluelda["packs"][0]["limitations"] if l["kind"] == "specific"]
        self.assertIn("75", limitation["text"])
        self.assertEqual(limitation["check"]["result"], "met")

    def test_limitation_against_the_person(self):
        expected = {(76, None): "met", (70, True): "met", (70, False): "not_met", (70, "unknown"): "verify",
                    (60, True): "not_met"}
        for (age, chronic), result in expected.items():
            groups = {} if chronic == "unknown" else {CHRONIC: chronic, **(NO_RISK if chronic is False else {})}                 if chronic is not None else {}
            p = person(age, groups=groups)
            if chronic == "unknown":
                p["groups"].pop(CHRONIC, None)
            [efluelda] = copilot.reimbursement(p, ["Efluelda"])["products"]
            [limitation] = [l for l in efluelda["packs"][0]["limitations"] if l["kind"] == "specific"]
            self.assertEqual(limitation["check"]["result"], result, (age, chronic))

    def test_changed_sl_text_is_not_checked_automatically(self):
        changed = {"id": "EFLUELDA", "text": "Kostenübernahme für Personen ≥ 70 Jahre"}
        self.assertEqual(copilot.evaluate_limitation(changed, person(80))["result"], "verify")

    def test_product_not_on_the_sl(self):
        [zostavax] = copilot.reimbursement(None, ["Zostavax"], "Herpes zoster (shingles)")["products"]
        self.assertFalse(zostavax["found"])
        self.assertIn("Not found", zostavax["note"])

    def test_outdated_file_is_flagged(self):
        from datetime import date, timedelta
        release = date.fromisoformat(copilot.SYNC.status()["release"])
        later = copilot.SYNC.status(today=release + timedelta(days=copilot.STALE_DAYS + 5))
        self.assertTrue(any("days old" in w for w in later["warnings"]))


class Privacy(unittest.TestCase):
    def test_model_sees_aliases_not_the_person(self):
        p = person(76, allergies=["EGG"])
        aliases = Aliases(p, {row["code"]: row["name_en"] for row in chat.db.ingredients()})
        hidden = json.dumps(copilot.hide(assess(p), aliases), ensure_ascii=False)
        self.assertNotIn(p["birth_date"], hidden)
        self.assertNotIn("avian (egg) protein", hidden)
        self.assertIn("allergy1", hidden)
        self.assertNotIn("_compare", hidden)


class Conversation(unittest.TestCase):
    def assistant(self, script):
        return chat.Assistant(server.check, server.DOSE_TYPES, send=script)

    def test_vaccination_request_gives_cards_and_context(self):
        p = person(76, groups={CHRONIC: True})
        script = Script({"tool_calls": [call("assess_vaccination", vaccine="influenza")]},
                        {"tool_calls": [call("answer", text="**Eligible.** Verify before vaccinating.", medical=True)]})
        result = self.assistant(script).reply(
            [{"role": "user", "content": "I would like to give this patient an influenza vaccination"}], person=p)
        self.assertEqual([c["type"] for c in result["cards"]], ["assessment", "products"])
        self.assertEqual(result["context"]["vaccine"], FLU)
        self.assertEqual(sorted(result["context"]["products"]), ["Efluelda", "Fluarix", "Influvac", "Vaxigrip"])
        # The model got the result without the person's values
        tool_message = script.sent[1][0][-1]
        self.assertEqual(tool_message["role"], "tool")
        self.assertNotIn(p["birth_date"], tool_message["content"])
        self.assertIn('"class": "ELIGIBLE"', tool_message["content"])

    def test_follow_up_uses_the_context(self):
        context = {"vaccine": FLU, "products": ["Efluelda", "Fluarix", "Influvac", "Vaxigrip"]}
        script = Script({"tool_calls": [call("sl_reimbursement", vaccine="Influenza")]},
                        {"tool_calls": [call("answer", text="Prices: …", medical=True)]})
        result = self.assistant(script).reply(
            [{"role": "user", "content": "Show me the reimbursement information for all of them"}], context=context)
        system = script.sent[0][0][0]["content"]
        self.assertIn("products discussed: Efluelda, Fluarix, Influvac, Vaxigrip", system)
        self.assertEqual(result["cards"][0]["type"], "reimbursement")
        self.assertTrue(any(s["title"] == "BAG Spezialitätenliste" for s in result["sources"]))

    def test_one_product_keeps_the_others_in_the_context(self):
        context = {"vaccine": FLU, "products": ["Efluelda", "Fluarix", "Influvac", "Vaxigrip"]}
        script = Script({"tool_calls": [call("sl_reimbursement", products=["Efluelda"])]},
                        {"tool_calls": [call("answer", text="Efluelda: …", medical=True)]})
        result = self.assistant(script).reply([{"role": "user", "content": "What about Efluelda specifically?"}],
                                              context=context)
        self.assertEqual(result["context"], context)
        self.assertEqual([p["product"] for p in result["cards"][0]["data"]["products"]], ["Efluelda"])

    def test_assessment_needs_the_shared_person(self):
        script = Script({"tool_calls": [call("answer", text="Tick the box.", medical=False)]})
        self.assistant(script).reply([{"role": "user", "content": "Can I vaccinate this patient against flu?"}])
        tools = script.sent[0][1]
        self.assertNotIn("assess_vaccination", tools)
        self.assertIn("compare_vaccine_products", tools)
        self.assertIn("Share this person's details", script.sent[0][0][0]["content"])


if __name__ == "__main__":
    unittest.main()
