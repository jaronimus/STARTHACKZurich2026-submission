import csv
import unittest
from pathlib import Path

from Core import QueryDatabase
from Core.VaccineTree import canton_sources

ROOT = Path(__file__).resolve().parent.parent
PHARMASUISSE_ONLY = {"AI", "JU", "NW", "OW", "SH", "VD"}


class CantonPassagesTest(unittest.TestCase):
    def test_every_canton_with_its_own_text_is_quoted(self):
        with (ROOT / "Data" / "Cantonal_passages.csv").open(encoding="utf-8", newline="") as file:
            quotes = {row["canton"]: row["passage"] for row in csv.DictReader(file)}
        cantons = [row["code"] for row in QueryDatabase.query("SELECT code FROM cantons")]
        self.assertEqual(set(quotes), set(cantons) - PHARMASUISSE_ONLY)
        for canton in cantons:
            sources = canton_sources(QueryDatabase.vaccine_in_canton(canton, "Influenza"))
            found = [s["passage"] for s in sources if s["passage"]]
            self.assertEqual(found, [quotes[canton]] if canton in quotes else [], canton)
            self.assertTrue(all(s["summary"] for s in sources), canton)

    def test_pharmasuisse_gets_no_quote_of_the_canton(self):
        for row in QueryDatabase.query(
                "SELECT c.code, v.name FROM cantonal_permissions r JOIN cantons c ON c.id = r.canton_id "
                "JOIN vaccines v ON v.id = r.vaccine_id WHERE r.source_id = 'D04'"):
            info = QueryDatabase.vaccine_in_canton(row["code"], row["name"])
            self.assertIsNone(canton_sources(info)[0]["passage"], dict(row))


if __name__ == "__main__":
    unittest.main()
