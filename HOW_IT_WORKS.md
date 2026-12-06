# How the tool works

This describes the code as it is. For setup, see [`README.md`](README.md); for the case
requirements, see [`GSK_Case.md`](GSK_Case.md).

## 1. Overview

```mermaid
flowchart TD
    photo[Photo of vaccination record] --> scan[Booklet reader: local OCR]
    scan --> form[Form in the browser: pharmacist checks and completes]
    intake[Age, canton, health, allergies] --> form
    data[Documents, tables, rule files] --> db[(vaccines.db)]
    db --> engine[Rule engine]
    form --> engine
    engine --> view[Pharmacist view: answer, calculation, sources]
    engine --> handout[Patient handout and information sheet]
    db --> chat[Optional chat assistant]
    engine --> chat
```

The central idea: **code decides, language models do not.** The rule engine and the patient
texts use no language model. The optional chat uses one to look things up and phrase answers.

A small web server (`UI/server.py`) connects the parts. It listens on `127.0.0.1` only.

| Request | Does |
|---|---|
| `GET /api/setup` | Lists for the form: cantons, vaccines, dose types, translations |
| `POST /api/scan` | Reads one photo |
| `POST /api/check` | Runs the rule engine |
| `POST /api/handout` | Builds the patient handout |
| `POST /api/info-sheet` | Builds the information sheet |
| `POST /api/chat` | Chat assistant |
| `GET /vaccine-prices.json` | Price list |

## 2. A visit at the counter

1. The pharmacist enters the canton and date of birth, and the vaccination history by hand or
   from photos.
2. The rule engine answers for each selected vaccine.
3. It asks about a health group only where the answer is still needed. Each reply runs the
   check again.
4. The pharmacist reads the status, the permission, the calculation and the sources.
5. After vaccinating, "Vaccinated today" adds the dose and the next date is recalculated.
6. The pharmacist prints the handout.

## 3. Where the rules come from

`Core/CreateEmptyDatabase.py` defines the tables and `Core/FillDatabase.py` fills them from
`Data/`. The engine reads the database read-only.

| Table | Answers |
|---|---|
| `schedule_rules` | Is the person due, and when? |
| `cantonal_permissions`, `canton_conditions` | May a pharmacy in this canton give it? |
| `coverage_rules` | Does basic insurance pay? |
| `doctor_order_rules` | When is a doctor's order needed? |
| `coadministration_rules` | Can the due doses be given at the same visit? |
| `products`, `ingredients` | Which products does an allergy rule out? |
| `sources` | Which document and version? |

Schedule, insurance, doctor-order and co-administration rules carry a page and the original
German passage. Cantonal rules quote the canton's own text in its language (German, French or
Italian), from `Data/Cantonal_passages.csv`, next to an English summary. The build stops on several kinds of mistake, such as an unknown vaccine name in
the insurance mapping, instead of silently losing a rule.

**To change a rule:** edit the file in `Data/`, rebuild the database (see the README) and run
the tests.

## 4. The rule engine (`Core/VaccineTree.py`)

The entry point is `check_person(canton, birth_date, groups, doses, ...)`.

### Facts about the person

The engine distinguishes "no" from "not known":

| Input | Meaning |
|---|---|
| Group is `true` / `false` / absent | Yes / no / not asked yet |
| Doses are `[]` | Documented: none given |
| Doses are `None` | No documentation |
| Date or product is `None` | Unreadable |

Persons under 16 get `INFO_MISSING`: the rules do not cover them.

### Is a dose due?

Each part with its own schedule (for example tetanus, pertussis, polio) is checked separately.

1. Rules are tried in priority order. The first whose age, dose count, risk group and product
   conditions fit applies.
2. The due date is the last dose plus the rule's interval, and not before the minimum age.
3. Annual vaccines follow the season starting 15 October.
4. If the person would be too old for the rule on that date, the engine looks again from the
   later age.

| Status | When |
|---|---|
| `UP_TO_DATE` | No dose due, complete, optional, or no recommendation |
| `BOOSTER_DUE` | A booster or the next annual dose is due |
| `CATCH_UP_NEEDED` | Another dose is due |
| `INFO_MISSING` | A needed fact is missing, a doctor decides the schedule, or the sources do not cover the case |

**Follow-up questions:** the engine tries each unknown group as "yes". It asks only if that
could change the status or date. For permission it also asks the conditions of the canton,
unless a doctor is already required.

**Show calculation:** the engine records each step (rule, last dose, interval, season, next
date) while calculating, so the explanation is the calculation itself.

### May this pharmacy give it?

This is checked when a dose could be given.

| Result | Meaning |
|---|---|
| `YES` | The pharmacy may give it |
| `NO_DOCTOR_NEEDED` | **A doctor is needed** (read it as "no: doctor needed") |
| `UNKNOWN` | A question is open or information is missing |

A doctor is needed when, for example:

- the vaccine is not on the cantonal list, or only follow-up doses are allowed and this is the first;
- the person is below the cantonal minimum age;
- the person is pregnant or immunodeficient;
- the vaccination status is unknown;
- it is a catch-up of diphtheria, tetanus or polio basic immunisation;
- every product contains something the person is allergic to;
- a condition of the canton excludes the person.

In that case the engine also lists other cantons where a pharmacy could give the dose.

### Other results

- **Insurance** is reported separately from permission: `COVERED`, `NOT_COVERED` or `UNKNOWN`,
  with the date it starts or ends where age decides.
- **Same visit:** for two or more due doses, each pair is checked. A pair no rule covers stays
  `UNKNOWN` and points to the product information.
- **Conflicts:** where the cantonal value differs from the pharmaSuisse overview, both are shown.

## 5. Booklet reader (`scanner/`)

Runs on this computer with the default settings.

1. **Photo check:** warns about dark, blurry or cut-off photos and turns rotated ones.
2. **First reading:** OCR reads the text.
3. **Layout:** the photo is sorted into one of two formats. Older booklets (date first, vaccine
   name next to it) are analysed from the text (`booklet_scanner.py`). The official BAG
   certificate (one row per vaccine, X marks per disease) is read row by row
   (`certificate_reader.py`).
4. **Checks:** real date, not in the future, after birth, in order, vaccine name found.
5. **Second reading:** a second model reads each date again (set by `VERIFY`).
6. **Result:** entries are *accepted*, *unclear* or *ignored* (not vaccinations).

If the two readers disagree, neither wins. In the app an unclear entry arrives **without a
date**; the readings are offered only as suggestions. No entries found does not mean there are
none, and the tool says so.

Accepted entries can still be wrong. In the test set, 6 of 184 were wrong and 15 were missed
([details](benchmarks/booklet_accuracy.md)), so every entry needs a look.

## 6. Patient explainer (`patient_explainer/`)

It turns the engine's results into pre-written sentences in DE, FR, IT and EN. Results are
grouped once, independent of language: given today, possible here, doctor needed, not clear
yet, no dose due.

- If results contradict each other, the handout takes the cautious reading and warns the pharmacist.
- If the pharmacist marks a due vaccination as approved by a doctor, it counts as possible here.
- A neutrality check blocks listed brand names and promotional wording.
- QR codes link to Infovac.

Details: [`patient_explainer/README.md`](patient_explainer/README.md).

## 7. Chat assistant (`UI/chat.py`, optional)

The model gets tools that query the database and run the same check as the form.

- A medical answer without a tool result from the same turn is refused. This ensures a lookup
  happened; it does **not** prove that every sentence matches it.
- The page shows the sources returned by the tools.
- Questions in which personal details are detected, and requests to store them, are not sent.
  Detection is pattern-based and can miss things.
- If the pharmacist shares the person in the form, the model sees aliases such as `dateOfBirth`
  instead of the values.

### Copilot (`UI/copilot.py`)

For one vaccination of the person in the form ("I would like to give this patient an influenza
vaccination") the chat has three more tools. Code decides; the model only phrases. The page draws
the tool data itself as cards and tables (eligibility, products, reimbursement), not from the model's text.

| Tool | Answers | From |
|---|---|---|
| `assess_vaccination` | Eligible / with precautions / contraindicated / insufficient information, with reasons and follow-up questions. Kept apart: recommendation, pharmacy permission, insurance | Rule engine, allergy database, products |
| `compare_vaccine_products` | Products as suitable / to verify / unsuitable with reasons, key differences for this person, a preference only where a source states one | `Data/product_information.json`, allergy database, SL |
| `sl_reimbursement` | Per product: public price, pack, SL status, limitations (checked against the person where a rule exists), validity dates, official link, release | `UI/vaccine-prices.json` |

- **Product facts** (`Data/product_information.json`) are quoted from official BAG documents, each with
  source and verbatim quote. A fact no source states is shown as "not stated", never filled in.
- **A missing allergen entry is not "allergen-free"**: a product without composition data, or whose data
  describes an earlier formulation, is "to verify" for a person with allergies.
- **SL limitations** are checked automatically only where a rule exists for exactly the text BAG
  publishes (SHA-256 of the text). If BAG changes the text, the check falls back to "verify".
- **Missing information** (allergies not asked, open questions of the rule engine) gives "Insufficient
  information" and the questions to answer in the form, never "eligible".
- **Context**: the answer returns the vaccine and products discussed; the page sends them with the next
  question ("all of them", "what about Efluelda?") and drops them with a new person or another birth date.
- **SL freshness**: `SLSync` asks BAG's resources API (product data only) at most every 6 hours, in the
  background. A newer release starts the monthly job once; an old file (over 45 days) is flagged in the
  answer. `SL_AUTO_SYNC=0` turns this off.
- Lookups are local and indexed, so a bulk lookup of every product needs no network requests.
  Nothing about the person is sent to any medication database.

## 8. Prices (`bag_prices/`)

A monthly job downloads the BAG Spezialitätenliste, checks it and writes
`UI/vaccine-prices.json`: prices, and per pack the SL status, listing and reimbursement dates, cost
share, authorisation holder and the limitation texts (used by the Copilot). If a check fails, the old file stays. The pharmacy chooses the
product; none is preselected. Details: [`bag_prices/README.md`](bag_prices/README.md).

## 9. Missing or conflicting information

| Situation | What happens |
|---|---|
| Unknown history, date or product | `INFO_MISSING` and a question |
| No documentation at all | `INFO_MISSING`, doctor needed |
| Sources do not cover the case | `INFO_MISSING` with the passages to check |
| Unanswered health question that matters | Permission stays `UNKNOWN` |
| Canton and pharmaSuisse differ | Both shown as a conflict |
| Unsure OCR reading | Date left empty for the pharmacist |

## 10. Known limits

- Six cantons (AI, JU, NW, OW, SH, VD) have no cantonal text, only the pharmaSuisse overview. It
  is a table of symbols with nothing to quote, so they show a **summary**.
- The cantonal quotes were copied on 05.12.2026, after the data pack was frozen, and are one
  passage per canton. It may not name every condition or vaccine exception of the summary.
- The Glarus link in the cantonal table is dead. Its quote comes from the law collection's version
  of 01.10.2024, newer than the 2020 version the table was checked against.
- Two defaults are assumptions in the code: persons outside Ticino count as being in a TBE risk
  area, and persons over 60 are not asked about pregnancy (not from a source).
- OCR thresholds were tuned on the test photos and need checking on new ones.
- Rules are updated by hand from the documents. Only prices update automatically.
