# Vaccine Counter Assistant

Prototype for the GSK case *The Trusted Vaccine Navigator* at START Hack League Zürich 2026
(full brief: [`GSK_Case.md`](GSK_Case.md)).

From 1 January 2027, trained pharmacists in Switzerland may give recommended vaccinations to
people aged 16+. The assistant helps them answer at the counter: is this person due, which
vaccine, may the pharmacy give it in this canton, and why.

> A hackathon prototype, not a medical device. The pharmacist decides.

[![Demo video: click to play](pitch/public/demo-poster.png)](pitch/public/demo.mp4)

*Demo video (click the image): [`pitch/public/demo.mp4`](pitch/public/demo.mp4)*

## What it does

- **Counter Assistant:** takes age, canton, health situation and vaccination history, asks
  follow-up questions, and gives a status, next dose date, pharmacy permission, calculation and
  sources per vaccine.
- **Patient Explainer:** a printable, brand-neutral handout in DE, FR, IT or EN, and an
  information sheet for vaccinations that are possible but were not given.
- **Booklet Reader:** reads photos of a paper vaccination record with OCR on this computer.
  Unsure entries are left for the pharmacist to fill in.
- **Price estimate:** uses public prices from the BAG Spezialitätenliste.
- **Chat assistant** (optional, off by default): answers from the rule database and rule engine.

Rules (ages, intervals, permissions, insurance) are decided by code and a SQLite database, not
by a language model.

## Quick start

Needs Python 3.10 or newer. Run from the project root:

```bash
python UI/server.py          # opens http://127.0.0.1:8000
python UI/server.py 8080     # another port
```

The app itself uses the standard library, and the database is included. The server also prints
an address for other devices on the local network (for example a tablet at the counter).

### Try it

1. Start the server. The page opens in the browser.
2. Enter the person's details and canton. Optionally choose a photo from [`Booklets/`](Booklets/)
   under *Photos of the record* and click *Read doses from the photos* (needs the OCR package
   below).
3. Check the read entries, then look at each vaccine: status, next dose, whether the pharmacy may
   give it in this canton, and the sources.
4. Print the patient handout. An exported example: [`examples/handout_example.html`](examples/handout_example.html).

All people and booklets in this repository are fictional (the case's test data pack).

Optional packages:

| For | Install |
|---|---|
| Reading photos of a record | `pip install rapidocr_onnxruntime` |
| Rebuilding the database | `pip install polars openpyxl` |
| Zurich time for the price job on Windows | `pip install tzdata` |

### Chat assistant

Set these before starting the server to use any OpenAI-compatible API:

| Variable | Meaning |
|---|---|
| `LLM_API_KEY` | API key, if the API needs one |
| `LLM_BASE_URL` | API address. Default: `https://api.tokenfactory.us-north1.nebius.com/v1/` |
| `LLM_MODEL` | Model name. Default: `zai-org/GLM-5.3-Flash` |

The chat is on when `LLM_API_KEY` or `LLM_BASE_URL` is set.

## Privacy

- The server stores and logs no patient data. The browser keeps the price list choices.
- OCR runs locally with the default settings.
- With the chat on, typed questions go to the configured API. Questions in which personal
  details are detected are not sent. The person in the form is shared only if the pharmacist
  allows it, with personal values replaced by aliases (see `UI/chat.py`).

## Project layout

| Path | Content |
|---|---|
| `Core/` | Rule engine (`VaccineTree.py`) and database scripts |
| `UI/` | Local web server, page, translations, chat |
| `patient_explainer/` | Handout and information sheet ([README](patient_explainer/README.md)) |
| `scanner/` | Booklet OCR and its models ([README](scanner/README.md)) |
| `bag_prices/` | Monthly price job ([README](bag_prices/README.md)) |
| `Data/` | Official documents, cantonal table and rule files |
| `Databases/` | `vaccines.db` |
| `Booklets/` | Test vaccination records |
| `examples/` | Placeholder inputs and an example handout ([README](examples/README.md)) |
| `benchmarks/` | Database speed and booklet accuracy |
| `tests/` | Test suite |
| `pitch/` | Pitch slides (Slidev) and the demo video |
| `Design/` | Visual design notes for the page |

The data pack, its document versions and the precedence rules between sources are listed in
`GSK_Case.md` §5.

## Development

```bash
python -m unittest                      # tests
python benchmarks/BenchmarkDatabase.py  # database speed
python benchmarks/BookletAccuracy.py    # OCR and status accuracy (needs the OCR package)
python -m bag_prices run                # update the vaccine prices
```

To rebuild the database after changing the rule data, delete `Databases/vaccines.db`, then run:

```bash
python Core/CreateEmptyDatabase.py
python Core/FillDatabase.py
```

## Booklet reader accuracy

On 12 test records with 184 entries (reference date 05.12.2026):

| Reading result | Entries |
|---|---|
| Correct | 116 |
| Shown to the pharmacist to check | 49 |
| Wrong | 6 |
| Missed | 15 |

**Check every entry against the booklet**, including accepted ones. The status per vaccine
matched the true record in 108 of 132 cases from accepted entries alone, and 131 of 132 after
the unclear and missed entries were filled in. Details:
[`benchmarks/booklet_accuracy.md`](benchmarks/booklet_accuracy.md).

## Team

- Melanie-Tianyi Bu
- Jaron Althoff
- Luka Schmid Canez
- Henry Everhart  