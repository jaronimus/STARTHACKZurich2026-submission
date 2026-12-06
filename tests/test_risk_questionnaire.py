import csv
import unittest
from pathlib import Path

from Core import RiskQuestionnaire as rq

ROOT = Path(__file__).resolve().parent.parent


def answers(general="yes", other_conditions="", **categories):
    """categories: id -> "no" | "unsure" | [item ids] (yes with these) | ("other",) (yes, something else)"""
    given = {}
    for key, value in categories.items():
        cid = key.lstrip("c")
        if isinstance(value, str):
            given[cid] = {"answer": value}
        elif value == ("other",):
            given[cid] = {"answer": "yes", "items": [], "other": True}
        else:
            given[cid] = {"answer": "yes", "items": list(value)}
    return {"general": general, "categories": given, "other_conditions": other_conditions}


def all_no(general="yes", **changes):
    data = rq.load()
    names = {c["id"]: "no" for c in data["categories"] if general != "no" or c["name"] in rq.SPECIAL}
    names.update({key.lstrip("c"): value for key, value in changes.items()})
    return answers(general, **{f"c{k}": v for k, v in names.items()})


class ParseTest(unittest.TestCase):
    def setUp(self):
        self.data = rq.load()
        self.items = {i["name"]: i for c in self.data["categories"] for i in c["items"]}

    def test_categories_in_the_order_of_the_file(self):
        self.assertEqual([c["id"] for c in self.data["categories"]], [str(n) for n in range(1, 19)])
        self.assertEqual(self.data["categories"][0]["name"], "Kardio-vaskuläre Erkrankungen")

    def test_headings_on_two_lines_are_one_condition(self):
        for name in ("Solider maligner Tumor unter aktiver zytotoxischer Chemotherapie",
                     "Autoimmunkrankheit, welche eine Immunsuppression erfordert",
                     "Angeborene Immundefizienz / Variables Immundefektsyndrom",
                     "Mangel im klassischen oder alternativen Weg der Komplementaktivierung"):
            self.assertIn(name, self.items)

    def test_headings_after_each_other_share_the_vaccinations(self):
        names = [i["name"] for i in self.data["categories"][0]["items"]]
        self.assertEqual(len(names), 6)
        for name in names[2:]:
            self.assertEqual([v["name"] for v in self.items[name]["rules"]["vaccines"]], ["Covid-19"])

    def test_markers_and_conditions(self):
        copd = self.items["Chronisch obstruktive Pneumopathie (COPD)"]["rules"]
        self.assertEqual([(v["name"], v["star"]) for v in copd["vaccines"]],
                         [("Influenza", False), ("Covid-19", True), ("Pneumokokken", True), ("Herpes Zoster", True)])
        self.assertEqual(copd["conditions"], ["Krankheitsstadium beachten."])
        transplant = self.items["Empfänger einer Solidorgantransplantation"]["rules"]
        hep_a = next(v for v in transplant["vaccines"] if v["name"] == "Hepatitis A")
        self.assertEqual(transplant["footnotes"][hep_a["footnote"]], "Hepatitis A 12 Monate nach Lebertransplantation.")
        self.assertEqual(self.items["Frühgeburt"]["rules"]["conditions"],
                         ["Geburt vor der 32+0 Schwangerschaftswoche ODER Geburtsgewicht < 1500 g"])
        self.assertEqual(self.items["Schweres Asthma"]["rules"]["conditions"],
                         ["Verlängerte oder häufige Behandlung mit oralen Steroiden."])

    def test_every_text_has_plain_english_and_a_translation(self):
        texts = set(self.data["legend"].values()) - {self.data["legend"]["(1)"]}   # (1) is in the item itself
        for category in self.data["categories"]:
            texts.add(category["name"])
            for item in category["items"]:
                r = item["rules"]
                texts.update([item["name"], *r["conditions"], *r["footnotes"].values(), *r["examples"],
                              *r["includes"], *(v["name"] for v in r["vaccines"])])
                if r["effect"]:
                    texts.add(r["effect"])
        self.assertEqual(sorted(t for t in texts if t not in rq.EN), [])
        with (ROOT / "UI" / "translations.csv").open(encoding="utf-8-sig", newline="") as file:
            translated = {row["text"]: row for row in csv.DictReader(file)}
        english = {rq.en(t) for t in texts} | set(rq.PROTECTS.values())
        for text in english:
            self.assertIn(text, translated, text)
            for lang in ("de", "fr", "it"):
                self.assertTrue(translated[text][lang], f"{text} ({lang})")
        vaccines = {v["name"] for c in self.data["categories"] for i in c["items"] for v in i["rules"]["vaccines"]}
        self.assertEqual(vaccines - set(rq.PROTECTS), set())


class QuestionnaireTest(unittest.TestCase):
    def test_special_groups_are_asked_separately(self):
        q = rq.questionnaire()
        self.assertEqual([c["label"] for c in q["special"]], ["Pregnancy", "Babies born too early", "Newborn babies"])
        self.assertEqual(len(q["chronic"]), 15)
        self.assertEqual(q["chronic"][0]["label"], "Heart and blood vessels")
        pregnancy = q["special"][0]["options"]
        self.assertEqual(pregnancy[0]["items"], ["16.1", "16.2"])
        self.assertEqual(q["special"][1]["options"][0]["conditions"],
                         ["Born before week 32+0 of pregnancy, or birth weight under 1500 g."])


class RecommendTest(unittest.TestCase):
    def names(self, result):
        return [r["vaccine"] for r in result["recommendations"]]

    def test_nothing_applies(self):
        result = rq.recommend(all_no(general="no"))
        self.assertEqual(result["recommendations"], [])
        self.assertEqual(result["review"], [])
        self.assertTrue(result["preliminary"])

    def test_no_skips_the_chronic_categories(self):
        result = rq.recommend(all_no(general="no", c1=["1.1"]))
        self.assertEqual(result["recommendations"], [])

    def test_one_condition(self):
        result = rq.recommend(all_no(c1=["1.1"]))
        self.assertEqual(self.names(result), ["Influenza", "COVID-19", "Pneumococcal"])
        covid = result["recommendations"][1]
        self.assertEqual(covid["reasons"], [{"category": "Heart and blood vessels",
                                             "condition": "Heart failure (weak heart)", "effect": None}])
        self.assertEqual([c["text"] for c in covid["conditions"]],
                         ["Depends on the stage of the disease.", "Further conditions apply: the pharmacist checks them."])
        self.assertTrue(covid["protects"])

    def test_duplicates_merged_with_every_reason(self):
        result = rq.recommend(all_no(c1=["1.1"], c7=["7.1"], c3=["3.2"]))
        names = self.names(result)
        self.assertEqual(len(names), len(set(names)))
        influenza = result["recommendations"][names.index("Influenza")]
        self.assertEqual([r["condition"] for r in influenza["reasons"]],
                         ["Heart failure (weak heart)", "Cirrhosis of the liver", "Diabetes"])
        self.assertIn("Hepatitis A", names)

    def test_footnote_only_for_its_vaccination(self):
        result = rq.recommend(all_no(c9=["9.2"]))
        texts = {r["vaccine"]: [c["text"] for c in r["conditions"]] for r in result["recommendations"]}
        self.assertEqual(texts["Hepatitis A"], ["Hepatitis A: 12 months after a liver transplant."])
        self.assertEqual(texts["Hepatitis B"], [])

    def test_single_condition_category_needs_no_choice(self):
        result = rq.recommend(all_no(c4=[]))
        self.assertEqual(self.names(result), ["Influenza", "Pneumococcal", "Meningococcal (A, C, W, Y and B)"])
        self.assertEqual(result["review"], [])

    def test_pregnancy(self):
        result = rq.recommend(all_no(general="no", c16=["16.1", "16.2"]))
        self.assertEqual(self.names(result), ["Influenza", "COVID-19", "RSV", "Pertussis"])
        rsv = result["recommendations"][2]
        self.assertEqual(rsv["reasons"][0]["effect"], "The mother's antibodies protect the newborn baby.")

    def test_not_sure_and_other_go_to_the_pharmacist(self):
        result = rq.recommend(all_no(general="unsure", c2="unsure", c5=("other",), c7=[],
                                     c17="unsure"))
        kinds = [(r["kind"], r.get("category")) for r in result["review"]]
        self.assertEqual(kinds, [("general_unsure", None), ("category_unsure", "Lungs"),
                                 ("other_in_category", "Kidneys"), ("no_condition_chosen", "Metabolism"),
                                 ("category_unsure", "Babies born too early")])
        self.assertEqual(result["recommendations"], [])

    def test_other_conditions_text(self):
        data = all_no(general="no")
        data["other_conditions"] = "  Epilepsie  "
        self.assertEqual(rq.recommend(data)["review"], [{"kind": "other_conditions", "text": "Epilepsie"}])

    def test_unanswered_is_flagged(self):
        result = rq.recommend(answers(general="yes"))
        self.assertEqual(len(result["review"]), 18)

    def test_bad_answers(self):
        for bad in ({}, {"general": "maybe"}, [], {"general": "yes", "categories": {"1": {"answer": "yes", "items": ["9.9"]}}},
                    {"general": "yes", "categories": []}):
            with self.assertRaises(ValueError):
                rq.recommend(bad)


if __name__ == "__main__":
    unittest.main()
