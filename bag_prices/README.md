# BAG vaccine prices (monthly job)

Loads the official public prices of our vaccines from the **BAG Spezialitätenliste (SL)** into
`UI/vaccine-prices.json`. The app reads that file from its own server (same origin, so no CORS),
fills the price list from it and prints the source with its release date on the patient sheet.
Only product and price data is read or written. Nothing about patients.

Standard library only (Python 3.10+). No HTML scraping, and no Compendium/HCI data.

## Source

BAG no longer publishes the SL as XML (the old `XMLPublications.zip` link now redirects to the
website). The current download page offers **Excel** and **FHIR NDJSON** only. The job uses the FHIR file:

| What | Where |
|---|---|
| Current release (what BAG's own download page uses) | `GET https://epl.bag.admin.ch/api/sl/public/resources/current` with header `Accept-Language: de`. Without that header every field is `null`. |
| File | `https://epl.bag.admin.ch/static/` + `fhir.fileUrl`, e.g. `sl/publication/fhir/foph-sl-publication-20261202-de.ndjson` (~95 MB) |
| Format | One FHIR `Bundle` per line, profiles from the CH-EPL guide <http://fhir.ch/ig/ch-epl> |

Per Bundle the job reads the ATC code, the index therapeuticus and the names (DE/FR/IT) from
`MedicinalProductDefinition`. From each `PackagedProductDefinition` it reads the pack description
and the GTIN. From the `RegulatedAuthorization` of type *Reimbursement SL* (`756000002003`), in its
`reimbursementSL → productPrice` extensions, it reads the retail price (`756002005001`, Publikumspreis)
and the ex-factory price (`756002005002`). When there are several prices of one type, the latest
`changeDate` counts. The release date comes from the file name (`…-20261202-…`).

From the same `reimbursementSL` extension it also keeps the SL status, listing period, expiry date,
cost share and BAG dossier number; from the contained `Organization` the authorisation holder; and from
each `indication → regulatedAuthorization-limitation` the limitation (status, period, code) with its text
from the referenced `ClinicalUseDefinition`. These go into the optional `sl` object of each pack.

No HTML scraping: the SL website (sl.bag.admin.ch) has no documented search API, so the official FHIR
export is the source. The Copilot links to `https://sl.bag.admin.ch/sl?search=<product>&page=1&size=25`
for each product.

## Run it

```bash
python -m bag_prices run              # "run now": fetch, check, publish (no-op if already published)
python -m bag_prices run --if-due     # what the scheduler calls: only on run days
python -m bag_prices due              # shows this month's run day
python -m bag_prices run --file foph-sl-publication-20261202-de.ndjson   # use a file you downloaded
python -m unittest tests.test_bag_prices tests.test_prices_e2e           # tests
```

Exit codes: `0` published / already up to date / not a run day, `1` download or source failed,
`2` safety check failed, `3` price changes need review. Any code other than 0 means the old file stays.

Settings are in `config.json`: URLs, schedule, thresholds and paths. Set `alertWebhookUrl` to a
Teams/Slack/webhook URL to get a message on failure. Without it you only get the alert file and the exit code.

### Schedule

BAG publishes on the first working day of the month. The job runs on the **2nd working day at
06:00 Europe/Zurich** (Mon–Fri without Zurich public holidays). It retries daily until day 10, in
case BAG is late or a run failed. A release that is already published is not downloaded again,
so a daily trigger is cheap:

```bash
# cron (server clock in Europe/Zurich)
0 6 * * *  cd /path/to/project && python -m bag_prices run --if-due
```

```powershell
# Windows Task Scheduler
schtasks /Create /TN "BAG vaccine prices" /SC DAILY /ST 06:00 /TR "cmd /c cd /d C:\path\to\project && python -m bag_prices run --if-due"
```

On Windows, `pip install tzdata` makes the job use Europe/Zurich time. Without it, it uses the computer's own time.

## Mapping to our vaccines

Only vaccine packs are kept: ATC J07, or index therapeuticus 08.08 when the ATC is missing.
The longest matching ATC prefix decides the price group:

| Group | ATC | | Group | ATC |
|---|---|---|---|---|
| `influenza` | J07BB | | `dt` | J07AM5\*, J07CA01 (dT ± polio, no pertussis) |
| `covid19` | J07BN, J07BX03 | | `pneumococcal` | J07AL |
| `tbe` | J07BA01 | | `menacwy` | J07AH08 |
| `shingles` | J07BK03 | | `menb` | J07AH09 |
| `dtpa` | J07AJ5\*, J07CA02 | | `rsv` | J07BX05 |

Three deviations from the original spec, each on purpose:
- **Meningococcal is split** into ACWY and B. They are two different shots, each billed on its own line.
- **`dt` is its own group**, so a plain dT booster is never priced as a dTpa product.
- **J07CA is limited to J07CA02**: J07CA06 and J07CA09 are infant combinations with Hib/HepB, and
  J07CA01 has no pertussis component, so it counts as `dt`.

If the ATC is missing, incomplete (e.g. `J07B`) or not specific enough (`J07AH…`, `J07BX…`),
generic name keywords in `mapping.py` decide (disease or antigen, e.g. "zoster", "ACWY"; never
brand names). A product whose name has no generic term stays unmapped for a person to check. Every J07 pack that matches no group is logged as
"not one of our vaccines" (hepatitis A/B, MMR, varicella, rotavirus, infant combinations). Packs
without a public price are left out and logged.

## vaccine-prices.json

Schema: `schema.json`. Every group is present; an empty list means the SL has no product for it
and the app uses the pharmacy's own price. Single-dose packs come first; the app offers only those
(`doses == 1`). Partial packs (*Teilpackung*: one dose from a box, no GTIN, ex-factory 0.00 →
`null`) are kept because their price is the official single-dose price.

```json
{ "schemaVersion": 1, "source": "BAG Spezialitätenliste", "sourceUrl": "https://epl.bag.admin.ch/…",
  "releaseDate": "2026-12-02", "downloadedAt": "2026-12-05T06:00:12+01:00", "sha256": "a91e…",
  "fileBytes": 94551824, "j07Packs": 61,
  "vaccines": { "influenza": [ { "name": "…", "names": {"de": "…", "fr": "…", "it": "…"},
      "pack": "Fertspr 0.5 ml", "gtin": "7680…", "atc": "J07BB02", "doses": 1, "partialPack": false,
      "publicPriceCHF": 26.85, "exFactoryCHF": 9.58, "priceValidFrom": "2026-10-01",
      "sl": { "holder": "…", "status": "Reimbursed", "listedFrom": "2026-10-01", "costSharePercent": 10,
              "limitations": [ { "id": "0808-NEU", "text": "Die Kostenübernahme der Impfstoffe …" } ] } } ], … } }
```

## Safety checks

Nothing is published if any of these fails. The previous file stays and an alert is raised.

| Check | Fails when |
|---|---|
| Download | HTTP status ≠ 200, size ≠ Content-Length, size outside `minBytes`–`maxBytes` |
| Structure | a line is not valid JSON or not a Bundle with a product; fewer than `minBundles` products; under 95 % carry the CH-EPL profile; no J07 pack; under 90 % of J07 packs have a public price |
| Pack count | J07 packs differ by more than ±30 % from the published file |
| Prices | a pack's public price (same GTIN, or name + pack for partial packs) changed by more than 20 % → **review** |
| Release | older than the published one → blocked; same → nothing to do |
| Empty | none of our groups has a priced product |

A group that had products last month and has none now is a warning in the report. It does not block.

Every run writes `Data/bag_prices/last-run.json`: status, errors, review list, unmapped and skipped
packs, counts. A failed run also writes `Data/bag_prices/ALERT.json`, which the next successful
run deletes. Before a new file is published, the old one is copied to `Data/bag_prices/archive/`.

## When a safety check fails

1. Open `Data/bag_prices/ALERT.json` and read `status` and `errors`.
2. **`failed`** (download/API): check that <https://sl.bag.admin.ch/sl> works in a browser. If BAG
   is late, the daily retry picks the release up. If the download page changed (the resources API
   gives no `fhir.fileUrl`), download the FHIR file by hand and run
   `python -m bag_prices run --file <file>`, then adapt `config.json`.
3. **`blocked`, structure**: BAG changed the format. Do not force it. Compare one Bundle with
   `fhir.py` and the CH-EPL guide, fix the parser, add the case to `tests/data/`, and run again.
4. **`blocked`, pack count ±30 %**: look at the J07 counts in the report. If the change is real
   (e.g. many products delisted), publish once with a temporarily raised `maxPackCountChange`.
5. **`review`, price change > 20 %**: check each line in `review` against the SL website. If they
   are correct: `python -m bag_prices run --accept-price-changes`.
6. Until it is fixed, the app keeps using the last good list. If that list gets too old (45 days),
   the app shows a warning on the price list. A pharmacy can also import a `vaccine-prices.json`
   made on another computer: Price list → *Import a price file*.

## In the app

- **Price list** (header button): per vaccine, a dropdown of the SL single-dose products
  (CHF price first) or *Own price*, plus the pharmacy service fee per vaccination. The choices are
  stored in the browser (`localStorage`).
- The source line *Prices: BAG Spezialitätenliste, release dd.mm.yyyy* is shown on the price list
  and with the estimate. The patient sheet prints *Source of vaccine prices: BAG
  Spezialitätenliste …, release dd.mm.yyyy* and *Estimated price – final amount at the till. Not
  an invoice.*
- Per patient, the vaccine price and fee can be changed. A changed price, or a group without an SL
  product, is marked *own price* (on the sheet: `*` with a footnote). Product names are shown to
  the pharmacist only, never printed.
- **Vaccine for this person** (in each result that is due and possible here, or given today):
  a dropdown of the products from the composition table (Unisanté), alphabetical, nothing
  preselected. Products the person must not get (allergy to an ingredient, or a live vaccine
  when pregnancy or immunodeficiency was answered "yes") are disabled and named. The chosen
  product shows its ingredients, live-vaccine warning, source, and the product type that counts
  for the next dates (e.g. PCV20). "Vaccinated today" waits for this choice, and the dose in the
  record gets the product type. The estimate then uses that product's SL price; if the SL has
  several packs of it (e.g. adult and child), the pharmacist picks the pack.
- Import fallback: a valid `vaccine-prices.json` can be imported. Of the server's list and the
  imported one, the newer release is used.

## Brand neutrality

The software never chooses or favours a brand. The pharmacy chooses.
- No product is preselected. Until the pharmacy chooses one in the price list (or types its own
  price), a vaccination has no vaccine price and the handout cannot be made without one. If a
  chosen product leaves the SL, the app asks the pharmacy to choose again; it does not pick a
  replacement.
- All products of a vaccine are listed the same way, alphabetically as in the SL. None is
  marked, recommended or placed first for any reason other than its name.
- Which products are on the list depends only on the SL and the ATC code (generic keywords as
  a fallback), not on a list of known brands.
- The patient sheet shows no product or manufacturer names (`patient_explainer/neutrality.py`).
