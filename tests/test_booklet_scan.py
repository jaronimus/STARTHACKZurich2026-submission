"""Reading a vaccination record: scanner/ turns OCR text pieces into entries,
UI/server.py turns those into doses for the form, UI/brand_names.py finds the brand. No OCR engine
or second reader needed: the OCR pieces are given, the second reading is off."""
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "UI"))
sys.path.insert(0, str(ROOT / "scanner"))

import booklet_scanner as scanner  # noqa: E402
import server  # noqa: E402
import vaccination_reader  # noqa: E402
from brand_names import find_brand, find_brand_name  # noqa: E402

TODAY = date(2026, 12, 5)
BRANDS = {"Boostrix": {"dT", "P"}, "Boostrix Polio": {"dT", "P"}, "FSME-Immun CC": {"TBE"},
          "FSME-Immun Junior": {"TBE"}, "VaxigripTetra": {"Flu"}, "Havrix 1440": set(),
          "Encepur N": {"TBE"}, "Encepur N Enfants": {"TBE"}, "Comirnaty Omicron XBB.1.5": {"COVID"},
          "Pneumovax 23 polysaccharidique (PPV)": {"Pneumo"}, "Prevenar 20": {"Pneumo"}}


class Names(unittest.TestCase):
    def test_brand_with_ocr_errors(self):
        self.assertEqual(find_brand("FSME-lmmun CC", BRANDS), "FSME-Immun CC")
        self.assertEqual(find_brand("BOOSTRIX®", BRANDS), "Boostrix")
        self.assertEqual(find_brand("Boostrlx", BRANDS), "Boostrix")

    def test_cut_or_first_word_only(self):
        self.assertEqual(find_brand("Vaxigrip", BRANDS), "VaxigripTetra")
        self.assertEqual(find_brand("FSME-Immun0,5ml", BRANDS), "FSME-Immun CC")
        self.assertEqual(find_brand_name("Comirnaty LP.8", BRANDS), ("Comirnaty Omicron XBB.1.5", "Comirnaty"))
        self.assertEqual(find_brand_name("Pneumovax23", BRANDS)[0], "Pneumovax 23 polysaccharidique (PPV)")
        self.assertIsNone(find_brand("Pneumokokken", BRANDS))   # not every pneumococcal vaccine

    def test_rn_read_as_m(self):
        self.assertEqual(find_brand("ComimatyCh.FE2o83", BRANDS), "Comirnaty Omicron XBB.1.5")

    def test_longest_brand_wins(self):
        self.assertEqual(find_brand("Boostrix Polio", BRANDS), "Boostrix Polio")
        self.assertEqual(find_brand("Encepur N Enfants", BRANDS), "Encepur N Enfants")

    def test_no_brand(self):
        self.assertIsNone(find_brand("Dr. A. Muster", BRANDS))
        self.assertIsNone(find_brand("12.03.2019", BRANDS))


def piece(x, y, text, w=200, h=34, score=0.95):
    return {"text": text, "score": score, "x1": x, "x2": x + w, "y1": y, "y2": y + h}


WIDTH, HEIGHT = 1000, 1400


def read(pieces):
    return scanner.read_booklet("", TODAY, (pieces, WIDTH, HEIGHT), verify_mode="off")


def page(rows, heading="Fruhsommer-Meningoenzephalitis (FSME)"):
    """One page: heading, table header, then (date, vaccine name) rows"""
    pieces = [piece(60, 60, heading, w=600), piece(60, 200, "Datum", w=80),
              piece(300, 200, "Impfstoff / Handelsname", w=300), piece(700, 200, "Stempel", w=150)]
    for i, (day, name) in enumerate(rows):
        y = 320 + 90 * i
        pieces.append(piece(60, y, day, w=150))
        if name:
            pieces.append(piece(300, y, name))
        pieces.append(piece(700, y, "Dr. A. Muster"))
    return pieces


class Scanner(unittest.TestCase):
    def test_table_above_personal_block_is_read(self):
        # Certificate page 'Andere Impfungen': the 'Datum' header was not read, the name / birth date
        # block under the table has personal words. The vaccinations count, the birth date does not.
        pieces = [piece(50, 100, "AndereImpfungen"), piece(50, 250, "Impfstott"),
                  piece(50, 300, "Encepur N"), piece(300, 300, "22.04.2021", w=150),
                  piece(50, 900, "Vorname:"), piece(50, 950, "Geburtsdatum:"), piece(300, 950, "08.08.1959", w=150)]
        result = read(pieces)
        self.assertEqual([h["date"] for h in result["history"] + result["unclear"]], ["2021-04-22"])
        self.assertEqual(result["date_of_birth"], "1959-08-08")

    def test_personal_data_page_is_skipped(self):
        pieces = [piece(50, 100, "Persönliche Daten"), piece(50, 200, "Vorname:"),
                  piece(50, 300, "Geburtsdatum:"), piece(300, 300, "08.08.1959", w=150)]
        result = read(pieces)
        self.assertEqual(result["history"] + result["unclear"], [])

    def test_dates_and_names_in_rows(self):
        result = read(page([("12.04.1999", "Encepur N"), ("06.03.2000", "FSME-Immun CC"),
                            ("03.10.2010", None)]))
        self.assertEqual([(h["date"], h["vaccine"]) for h in result["history"]],
                         [("1999-04-12", "tbe"), ("2000-03-06", "tbe")])
        # No name in the row: the vaccine is left empty, never taken from the page heading
        self.assertEqual([(u["date"], u["vaccine"], u["reason"]) for u in result["unclear"]],
                         [("2010-10-03", None, "no vaccine name found for this date")])

    def test_unsure_dates_are_not_accepted(self):
        result = read(page([("12.04.1999", "Encepur N"), ("0805.2015", "Encepur N"), ("2018", "Encepur N")]))
        self.assertEqual([h["date"] for h in result["history"]], ["1999-04-12"])
        unclear = {u["read_as"]: u for u in result["unclear"]}
        self.assertIn("dots missing", unclear["0805.2015"]["reason"])
        self.assertEqual(unclear["0805.2015"]["suggestions"][0]["date"], "2015-05-08")
        self.assertIn("only the year", unclear["2018"]["reason"])

    def test_future_date_is_a_note(self):
        result = read(page([("12.04.1999", "Encepur N"), ("01.05.2030", "Encepur N")]))
        self.assertIn("future", result["unclear"][0]["reason"])


def bag_form(rows):
    """One page of the BAG form: personal data above the table, then (name, date) rows with the name
    LEFT of the date, then the stamp column. A row's name may be None (second date in the same cell)"""
    pieces = [piece(60, 40, "Name:", w=60), piece(150, 40, "Muster", w=100), piece(350, 40, "Vorname:", w=90),
              piece(500, 40, "Lukas", w=80), piece(650, 40, "Geburtsdatum", w=120), piece(800, 40, "01.02.1996", w=120),
              piece(60, 200, "Impfstoff", w=100), piece(300, 200, "Datum", w=80),
              piece(700, 200, "Stempel/Unterschrift", w=200)]
    y = 320
    for name, day, stamp in rows:
        if name:
            y += 50
            pieces.append(piece(60, y, name))
        else:
            y += 30                      # written under the date above, in the same cell
        pieces.append(piece(300, y, day, w=150))
        if stamp:
            pieces.append(piece(700, y, stamp))
    return pieces


class Certificate(unittest.TestCase):
    def test_x_marks_decide_the_combination(self):
        item = {"vaccine": "dt", "name": "boostrix", "name_read": "Boostrix",
                "components": ["diphtheria", "tetanus", "pertussis", "polio"]}
        self.assertEqual(server.dose_type(item, server.brands()),
                         ("Diphtheria-tetanus-pertussis-polio (dTpa-IPV)", None))

    def test_layout_is_recognised(self):
        self.assertEqual(vaccination_reader.detect_layout([piece(60, 60, "Basisimpfungen")])[0], "certificate")
        self.assertEqual(vaccination_reader.detect_layout(page([("12.04.1999", "Encepur N")]))[0], "booklet")


class ServerDoses(unittest.TestCase):
    def doses(self, rows, heading="Fruhsommer-Meningoenzephalitis (FSME)"):
        return server.doses_from_booklet(read(page(rows, heading)), server.brands())

    def test_sure_entries_become_doses(self):
        found = self.doses([("12.04.1999", "Encepur N"), ("06.03.2000", "FSME-Immun CC")])
        self.assertEqual([(d["type"], d["date"], d["brand"]) for d in found["doses"]],
                         [("TBE (FSME)", "1999-04-12", "Encepur N"), ("TBE (FSME)", "2000-03-06", "FSME-Immun CC")])

    def test_unsure_entry_is_a_dose_without_date(self):
        found = self.doses([("0805.2015", "Encepur N")])
        dose = found["doses"][0]
        self.assertEqual((dose["type"], dose["date"]), ("TBE (FSME)", None))
        self.assertIn("08.05.2015", dose["note"])   # only a suggestion

    def test_unreadable_name_leaves_vaccine_empty(self):
        found = self.doses([("12.04.1999", "Encepur N"), ("03.10.2010", None)])
        self.assertEqual([(d["type"], d["date"]) for d in found["doses"]],
                         [("TBE (FSME)", "1999-04-12"), ("", "2010-10-03")])

    def test_brand_decides_type_and_product(self):
        found = self.doses([("12.03.2019", "Boostrix"), ("14.06.2022", "Revaxis"), ("01.10.2024", "Prevenar 20")],
                           heading="Diphtherie Tetanus")
        self.assertEqual([(d["type"], d["product"]) for d in found["doses"]],
                         [("Diphtheria-tetanus-pertussis (dTpa)", None), ("Diphtheria-tetanus-polio (dT-IPV)", None),
                          ("Pneumococcal", "PCV20")])

    def test_other_vaccines_and_notes_are_skipped(self):
        found = self.doses([("12.03.2019", "Twinrix"), ("01.05.2030", "Encepur N")])
        self.assertEqual(found["doses"], [])
        self.assertEqual(found["skipped"][0]["reason"], "Not needed for these checks")
        self.assertIn("future", found["skipped"][1]["reason"])


if __name__ == "__main__":
    unittest.main()
