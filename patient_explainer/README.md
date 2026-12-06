# Part A: Patient Explainer

Turns the rule engine's per-vaccine result (contract in `GSK_Case.md` §9.3) into a
short, neutral, plain-language handout the pharmacist can show or print for the
patient, in **DE / FR / EN / IT**.

Pure Python 3.10+ standard library. No LLM, no network, nothing stored.

## Usage

```bash
python -m patient_explainer examples/senior_zh.json --lang de           # text
python -m patient_explainer examples/senior_zh.json --lang de fr --format html -o handout.html
python -m patient_explainer examples/pregnant_vd.json --lang fr --format json
python -m unittest                                                     # tests
```

```python
from patient_explainer import explain, to_html
exp = explain(engine_payload, lang="fr")      # structured Explanation
html = to_html(exp, explain(engine_payload, lang="de"))   # bilingual handout
exp.warnings                                  # for the pharmacist view, never printed
```

## How it meets the case requirements

| Req. | How |
|---|---|
| R4 / §8 no LLM decisions | Only picks pre-written sentences for facts the rule engine already decided. |
| R6 same answer DE/FR | One language-independent grouping step, then per-language wording. Tests check identical keys, placeholders, categories, dates and sources in all languages. |
| R7 neutral, no brands | Generic disease names from `vaccines.json`; `neutrality.py` blocks known brand/manufacturer names and promotional wording in every output. |
| R8 no diagnosis | Doctor cases say only "in your situation this vaccination needs a doctor". The trigger (pregnancy, immunodeficiency, …) is not printed. |
| R2 "I don't know" | `INFO_MISSING` gets its own group with where to find the missing data. |
| R1 sources | Handout lists the documents (+ version/date) behind the answer. Exact passages stay on the pharmacist view. Results without a source raise a warning. |
| §9.2 conflicts | If the engine flags a doctor-needed reason but says `pharmacy_allowed=YES`, the handout says "doctor needed" (conservative) and warns the pharmacist. `UNKNOWN` permission never claims the pharmacy can vaccinate. |
| R9 privacy | Patient name and date of birth are on the handout only if the pharmacist adds them (off by default, not stored); nothing written to disk unless `-o` is used. |

## Grouping (what the patient sees first)

The handout never recommends a vaccination. It only says what is possible in this pharmacy.

0. **Vaccinated today** – `given_today=true` (set by the core when the record has a dose dated
   today, e.g. from the UI's "Vaccinated today" button), with the next possible date the engine
   calculated after counting that dose
1. **Possible here** – `BOOSTER_DUE` / `CATCH_UP_NEEDED` and `pharmacy_allowed=YES`
2. **Not possible here, doctor needed** – `pharmacy_allowed=NO_DOCTOR_NEEDED` or any doctor-needed flag
3. **Not clear yet** – `INFO_MISSING`, or due but `pharmacy_allowed=UNKNOWN` (the pharmacist checks)
4. **No dose due** – `UP_TO_DATE`, with the date from which the next dose is possible

**QR code: why this vaccination.** Every vaccination that is due (`BOOSTER_DUE` / `CATCH_UP_NEEDED`)
but was not given today (groups 1–3) gets a QR code on the handout and on the information sheet.
It links to the vaccine's Infovac page in the patient's language (`infovac` in `vaccines.json`;
EN/IT fall back to the Infovac home page) and is captioned "why the Swiss vaccination plan
recommends this vaccination". The QR encoder is `qr.py` (standard library only, inline SVG).

## Information sheet: possible, but not given today

When a vaccination is possible here (the "Possible here" group above) but was not given today, the
pharmacist can print a separate **information sheet** for the patient to take home
(`info_sheet.py`; UI button "Information sheet: possible, not given"; `POST /api/info-sheet`;
CLI `--info-sheet`). For each such vaccination it shows what the disease is, the **possible
consequences of the disease** (`disease_risk` in `vaccines.json`), why the Swiss plan covers it,
possible side effects, when, where and cost, and the Infovac page. It adds what to tell the
pharmacist before a vaccination, what to do after one (15 minutes, call 144), what declining or
waiting means, and an optional box where the patient confirms they got the information. The list
comes from `explain()`, so it can never differ from the handout; it states facts, never advice,
and passes the neutrality guard.

## Estimated price for today's vaccinations

When a dose was given at this visit (`given_today=true`), the handout can show the **estimated
price** of today's vaccinations: vaccine price + pharmacy service fee per shot (plus an optional
consultation line). It is not an invoice; it says so on the sheet ("Estimated price – final
amount at the till. Not an invoice."). The UI prefills the vaccine price from the pharmacy's
price list (BAG Spezialitätenliste, see `bag_prices/README.md`) and the pharmacist can change it
per person. `explain(payload, lang, estimate={...})` checks that every vaccination given today is
on exactly one line (dTpa = diphtheria-tetanus + pertussis on one line) with amounts in CHF
(max. two decimals). The sheet cites the price source with its release date; lines with the
pharmacy's own price are marked `*`. Product names are never printed. See `estimate.py`.

## Input fields used

`vaccine` (`influenza`, `covid19`, `tbe`, `shingles`, `dt`, `dtp`, `pertussis`,
`pneumococcal`, `menacwy`, `menb`, `rsv`),
`status`, `pharmacy_allowed`, `next_dose_date`, `doctor_needed_flags`, `sources`,
an optional `given_today` (default `false`), an optional `insurance` (`COVERED` / `NOT_COVERED` / `UNKNOWN`, default `UNKNOWN`),
and an optional `other_cantons` (list of canton codes where a pharmacy may give a "doctor needed" vaccination; shown with the note that a new consultation in that canton is needed)
which the engine should fill from D02/D03.

## To do before the demo

- [ ] Check the disease one-liners in `vaccines.json` against Infovac (L01) and set `verified: true`.
- [ ] Check `disease_risk` in `vaccines.json` against Infovac (L01) and set
      `disease_risk_verified: true` per vaccine (until then the pharmacist view shows a warning).
- [ ] Native-speaker review of FR and IT wording.
- [ ] Confirm the final vaccine list at kick-off (add entries to `vaccines.json`).
- [x] Wire `explain()` to the real rule-engine output: `VaccineTree.check_person(...)["patient"]`
      is in this format (built by `for_patient_explainer`, tested in `tests/test_core_to_explainer.py`).
- [ ] Show the handout in the pharmacist UI.
