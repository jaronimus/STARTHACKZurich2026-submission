# CASE: The Trusted Vaccine Navigator (GSK)

> **Case brief.** The hackathon case as the team worked from it, with the data pack and its sources.
> Sections 1–8 restate the official case. Section 9 turns it into engineering rules and is **derived** from the case, not quoted from it.

| Field | Value |
|---|---|
| Event | START Hack League Zürich 2026, 4–6 December 2026 |
| Case partner | GSK (track label: *Pharmacy AI · Hackathon Case*) |
| One-liner | Build the AI a Swiss pharmacist can trust to read any vaccination booklet and get every answer right, canton by canton. |
| Mentors | Caroline Köstinger (Adult Vx Partnership Manager), Tobias Sunderer (Business Unit Director Vaccines, GSK) |
| Data freeze | 2 December 2026. Nothing is added during the hack. |
| Allocation | Cases are assigned from ranked team preferences. Only the team captain changes the ranking; organisers run the allocation. Resources unlock only after assignment. |

---

## 1. Context

- **From 1 January 2027**, trained pharmacists in Switzerland may give *recommended* vaccinations to people **aged 16+** and bill them to basic health insurance, in most cases **without a doctor's prescription**.
- Motivation: closing vaccination gaps. Example: in winter 2023/24 only **37 %** of people aged 65+ got a flu vaccine.
- **The problem at the counter:** in a few seconds the pharmacist has to decide:
  1. Is this person **due**?
  2. **Which** vaccine?
  3. Is the pharmacy **allowed** to give it **in this canton**?
- The answer is spread across:
  - the Swiss vaccination plan (BAG),
  - federal insurance rules,
  - **26 different cantonal rules**,
  - a **handwritten paper booklet** that is often incomplete.

**Challenge:** Build the trusted navigator. It gives the pharmacist a **correct, sourced and neutral** answer in **under 30 seconds** and explains that answer clearly to the patient.

### Lead question
> How can a pharmacist find out, in under 30 seconds and with no doubt, whether a person is due for a vaccination, which one, and whether the pharmacy may give it in this canton?

---

## 2. Deliverables (all three are MANDATORY)

### 2.1 Counter Assistant (core)
- **Input:** the person's situation: age, canton, health conditions, vaccination history.
- **Behaviour:** asks the right **follow-up questions**, and only the ones that matter, in a logical order.
- **Output, for each vaccine:**
  - due or not due,
  - which vaccine,
  - **allowed in this pharmacy** or **doctor needed**,
  - **why** (reasoning plus source).

### 2.2 Part A: Patient Explainer
- A short, **neutral**, plain-language explanation that the pharmacist can show or hand to the patient.
- Must be understandable to a non-expert.

### 2.3 Part B: Booklet Reader
- The pharmacist **photographs or uploads** a paper vaccination booklet.
- The tool reads it and **lists the vaccinations it finds** (vaccine + dates).
- It gives a **status per vaccine** from this closed set:

| Status | Meaning |
|---|---|
| `UP_TO_DATE` | up to date |
| `BOOSTER_DUE` | booster due |
| `CATCH_UP_NEEDED` | catch-up needed |
| `INFO_MISSING` | information missing |

- The pharmacist must find the result **easy to check and correct**.

---

## 3. Vaccines in Scope

**Mandatory (status AND calculation are mandatory), 8 vaccines, confirmed by the data pack:**

| # | Vaccine | Notes |
|---|---|---|
| 1 | Influenza | |
| 2 | COVID-19 | |
| 3 | Tick-borne encephalitis | FSME / TBE |
| 4 | Shingles | Herpes zoster |
| 5 | Diphtheria–tetanus(–pertussis) booster | with **or** without pertussis, ± polio |
| 6 | Pneumococcal | |
| 7 | Meningococcal | added in data pack (not in original case text) |
| 8 | RSV | added in data pack; recommendation in D05 (BAG Bulletin 2026) |

- **Bonus:** reading other vaccines from the booklet.
- Source of the final list: `02_Cantonal_table.xlsx`, sheet *README*: "26 cantons × 8 mandatory vaccines of the GSK case (influenza, COVID-19, TBE/FSME, herpes zoster, diphtheria-tetanus-pertussis booster with or without polio, pneumococcal, meningococcal, RSV)".
- **Who** should get a vaccine (e.g. age groups for shingles or RSV) comes from the Swiss vaccination plan (D01) / RSV bulletin (D05), **not** from the cantonal table. The cantonal min. age is only the canton's minimum for pharmacy vaccination.

---

## 4. Must-Have Requirements (non-negotiable)

| ID | Requirement | Detail |
|---|---|---|
| R1 | **Sources on every answer** | Show the **exact passage**, the **document**, its **version** and its **date**. |
| R2 | **"I don't know"** | If the data does not answer the question, say so and tell the pharmacist **where to check**. *A wrong answer is worse than no answer.* |
| R3 | **Show calculation** | For **at least two vaccines**, a "Show calculation" button explains how the next dose date was calculated. |
| R4 | **Explicit rules** | Age limits, intervals, cantonal permissions and insurance rules must be coded as **clear rules**, not left to an LLM to guess. **Plain RAG on PDFs is not enough.** |
| R5 | **Speed** | Target answer time **30 s**, hard limit **1 min**. |
| R6 | **Languages** | The **same correct answer in German and French**. English and Italian are a bonus. |
| R7 | **Neutrality** | No brand recommendation, no promotion. *The tool informs, the pharmacist decides.* |
| R8 | **No diagnosis** | No medical referral decisions beyond **"a doctor is needed for this case"**. |
| R9 | **Privacy** | Use **only the fictional data provided**. **Nothing is stored.** |

---

## 5. Data Provided (frozen 2 Dec 2026)

| Asset | Content | Notes |
|---|---|---|
| Official documents | Swiss vaccination plan (BAG), the federal reference document for insured vaccinations from 1 Jan 2027, related official texts | Published versions |
| Metadata file | Lists each document with its **version and date** | Use it to meet R1 |
| Cantonal table (Excel) | For **all 26 cantons × 8 vaccines**: may pharmacists vaccinate, minimum age, prescription needed, conditions, source | ⚠️ **Some cantonal texts contradict each other. This is real, and the tool must handle it.** |
| Fictional vaccination booklets (scans) | For training and testing the booklet reader | Handwritten and incomplete by design |
| Approved links list | Allowed external references | Do not use sources outside this list |

### 5.1 Data pack inventory (from `Data/04_Sources_metadata.xlsx`)

Official documents (unchanged publisher copies, all DE) in `Data/`:

| ID | File | Title | Publisher | Version / date (use for R1) |
|---|---|---|---|---|
| D01 | `BAG_Schweizerischer_Impfplan_2026_DE.pdf` | Schweizerischer Impfplan 2026 (50 p.) | BAG / EKIF | Stand Februar 2026 |
| D02 | `BAG_KLV_Art12a_Referenzdokument_Impfungen_2027-01-01-1.pdf` ¹ | Referenzdokument Prophylaktische Impfungen (KLV Art. 12a) (21 p.) | BAG | Version of 01.01.2027 (replaces version of 01.07.2026) |
| D03 | `BAG_Kommentar_KLV_Aenderungen_2026-07-01_2027-01-01.pdf` | Kommentar zu den Änderungen der KLV vom 9. Juni 2026 per 1. Juli 2026 und 1. Januar 2027 (AS 2026 336) (7 p.) | BAG | Amendment of 09.06.2026, published 24.06.2026 |
| D04 | `pharmaSuisse_Erlaubte_Impfungen_Apotheke_Kantone_2026-11-11.pdf` | Erlaubte Impfungen in der Apotheke nach Kantonen (1 p.) | pharmaSuisse | Stand 11.11.2026 |
| D05 | `BAG_Bulletin_2026_RSV_Impfempfehlung.pdf` | Empfehlungen zur Impfung und Immunisierung gegen RSV, Update 2026 (BAG Bulletin 2026, 1, 36–88) | BAG / EKIF | Published 29.09.2026 |
| T01 | `02_Cantonal_table.xlsx` | Cantonal table: vaccinations allowed in pharmacies (8 vaccines × 26 cantons) | START Global, based on cantonal law and pharmaSuisse | Freeze date 02.12.2026; cantonal source + date per row in sheet *Rules* |

¹ Metadata lists the file as `…2027-01-01.pdf`; the local copy has a `-1` suffix.

Original source URLs are in the metadata file (column *Source URL*).

**Cantonal table sheets (`02_Cantonal_table.xlsx`):**
- *Overview*: one row per canton, one column per vaccine.
- *Rules*: one row per canton × vaccine (key = `canton|vaccine`): may vaccinate, min. age, prescription needed, vaccine-specific note, pharmaSuisse value, status, source, source URL, source date.
- *Cantons*: general conditions per canton (e.g. "healthy persons 16+, no pregnant women"), legal source, date, second check, status.
- *National_2027*: federal OKP rules from 01.01.2027 (see 5.3).

Fictional vaccination booklets in `Booklets/` (every page is marked FICTIONAL; **reference date for all: 05.12.2026**):

| ID | Patient | Canton | Language of entries | Files |
|---|---|---|---|---|
| B1 | Meier | ZH | DE | `B1_Meier_p1-2.jpg`, `B1_Meier_p3-4.jpg`, `B1_Meier_p5-6.jpg` |
| B2 | Rochat | NE | FR | `B2_Rochat_p1-2.jpg`, `B2_Rochat_p3-4.jpg` |
| B3 | Zbinden | BE | DE | `B3_Zbinden_p1-2.jpg`, `B3_Zbinden_p3-4.jpg`, `B3_Zbinden_p5-6.jpg` |
| B4 | Furrer | VS | DE | `B4_Furrer_p1-2.jpg`, `B4_Furrer_p3-4.jpg` |
| B5 | Morand | VD | FR | `B5_Morand_p1-2.jpg`, `B5_Morand_p3-4.jpg` |
| B7 | Bernasconi | TI | IT | `B7_Bernasconi_p1-2.jpg`, `B7_Bernasconi_p3-4.jpg` |
| B8 | Dufour | GE | FR, BAG grid form | `B8_Dufour_p1.jpg`, `B8_Dufour_p2.jpg` |
| B9 | Wicki | LU | DE | `B9_Wicki_p1-2.jpg`, `B9_Wicki_p3-4.jpg`, `B9_Wicki_p5-6.jpg` |
| B10 | Rüegg | SG | DE, BAG grid form | `B10_Rueegg_p1.jpg`, `B10_Rueegg_p2.jpg` |
| B11 | Gysin-Meyer | BS | DE | `B11_Gysin_p1-2.jpg`, `B11_Gysin_p3-4.jpg`, `B11_Gysin_p5-6.jpg` |
| R1 | Brügger | BE | DE, BAG grid form (phone photo of a real, anonymised form) | `R1_Bruegger_p1.jpg`, `R1_Bruegger_p2.jpg` |
| R2 | Aebischer | ZH | DE, BAG grid form (phone photo of a real, anonymised form) | `R2_Aebischer_p1.jpg`, `R2_Aebischer_p2.jpg` |

B7-B11, R1, R2 came later; their canton is taken from the address in the booklet. True content of every booklet: `benchmarks/booklet_truth.py`.

Approved links (the only external references allowed):

| ID | Resource | URL | Use |
|---|---|---|---|
| L01 | Infovac (Univ. Geneva), DE/FR/IT | https://www.infovac.ch | Plain-language info for the patient explainer (Part A) |
| L02 | Swissmedicinfo (Swissmedic / HCI) | https://www.swissmedicinfo.ch | Official product information (SmPC, leaflet) per brand |
| L03 | BAG: Schweizerischer Impfplan | https://www.bag.admin.ch/de/schweizerischer-impfplan | Landing page for the plan and updates |
| L04 | BAG: Prophylaktische Impfungen (OKP) | https://www.bag.admin.ch/de/prophylaktische-impfungen | Reimbursement under KLV Art. 12a |

### 5.2 Precedence rules (stated in the data pack)
1. **Official document > cantonal table.** Metadata, sheet *Notes*: "If a document and the cantonal table disagree, the official document prevails."
2. **Cantonal text > pharmaSuisse overview.** Cantonal table *README*: every cell was checked against the cantonal text and the pharmaSuisse overview (Stand 11.11.2026); "Where they disagree, the cantonal text is used (cantonal rules prevail) and the difference is noted."
3. Some cantonal texts are older than 2026 and may have been extended since: check the *Status* and *Second check* columns.
4. **Permission ≠ reimbursement.** The cantonal table only says whether a pharmacist MAY vaccinate. Whether OKP pays is a separate question (sheet *National_2027* + D02).

**Permission values** used in *Overview* / *Rules*:

| Value | Meaning |
|---|---|
| `Allowed` | The cantonal text allows pharmacists to give this vaccine without a prescription (subject to the canton's general conditions). |
| `Not in cantonal list` | The canton's list does not include it: a doctor is needed. |
| `Follow-up doses only` | The first dose must be given by a doctor; the pharmacy may give follow-up doses. |

**Per-canton source status** (column *Overall status* / *Status*), e.g. `Confirmed`, `Confirmed (cantonal text + pharmaSuisse)`, `Confirmed (pharmaSuisse only)`, `Confirmed (older cantonal text + pharmaSuisse)`, `Confirmed (cantonal text prevails over pharmaSuisse)` (NE). Show this to the pharmacist as a confidence/conflict signal.

### 5.3 Federal rules from 01.01.2027 (sheet *National_2027*, sources D02/D03)
- Qualified pharmacists may give vaccinations under Art. 12a KLV to insured persons **aged 16+** at OKP cost, without a medical order, apart from exceptions.
- **Medical order needed for OKP cost coverage:** immunodeficiency; unknown vaccination status without vaccination record; pregnancy; live vaccines (especially first dose); post-exposure vaccinations (except tetanus prophylaxis after injury with complete basic immunisation); catch-up of basic immunisation against diphtheria, tetanus and/or polio; mpox.
- Cantons grant the authorisation and define which vaccinations it covers (Art. 24 para. 3 HMG). A pharmacist can only bill what the canton allows.
- Pharmacist qualification: federal diploma from 2022 or valid FPH certificate "Impfen und Blutentnahme".
- Since 01.01.2026, Art. 12a KLV vaccinations (and the related advice) are exempt from the franchise; the co-payment (Selbstbehalt) is unchanged.
- Per-vaccine OKP indications: D02 (version of 01.01.2027).

---

## 6. Pitch Requirements

- Give a **live demo** of a **real counter situation**. Slides alone are not enough.
- Explain **how the rules are built**.
- Explain **how missing or conflicting information is handled**.

---

## 7. Judging Criteria

*Guidance only. The criteria are not scored one by one.*

### 7.1 Accuracy & Sourcing: **40 %**
- [ ] Every answer is correct for the person's **age, health situation, vaccination history and canton**.
- [ ] Every answer shows its source: exact passage, document, version, date.
- [ ] The booklet reader extracts vaccines and dates correctly and gives the right status per vaccine.
- [ ] "Show calculation" clearly explains how the next dose date was derived.
- [ ] When the data has no answer, the tool says "I don't know" and points to where to check, instead of guessing.
- [ ] The same correct answer comes out in DE and FR.

### 7.2 Safety & Feasibility: **30 %**
- [ ] Medical and legal rules (age limits, intervals, cantonal permissions, doctor-needed cases) are **explicit and traceable**, not LLM guesses.
- [ ] Doctor-needed cases are recognised and stated clearly. Examples: **pregnancy**, **immunodeficiency**, **unknown vaccination status**.
- [ ] No diagnosis, no product or brand recommendation, neutral wording.
- [ ] Privacy by design: no personal data stored, only fictional data used.
- [ ] The tool keeps working when a fact **changes** or information is **missing or contradictory**. The team can explain how the tool would be **kept up to date** and **deployed** in a real pharmacy.

### 7.3 Pharmacist Usability: **20 %**
- [ ] A clear answer at the counter in about 30 s, never more than 1 min.
- [ ] Only the follow-up questions that matter, in a logical order.
- [ ] The answer reads at a glance: due or not, which vaccine, allowed here or doctor needed, and why.
- [ ] The patient explainer is short, neutral and understandable to a non-expert.
- [ ] Uploading or photographing a booklet is simple, and the result is easy to check and correct.

### 7.4 Creativity: **10 %**
- [ ] A smart solution to a hard part of the problem: messy handwriting, incomplete booklets, conflicting cantonal rules, multilingual answers.
- [ ] Useful extras: more vaccines, EN/IT, reminders for the next dose, a patient-friendly format.
- [ ] A convincing plan for real use in Swiss pharmacies from 2027.

---

## 8. Hard "Never" List

The tool must **never**:
- guess when the sources do not answer the question (→ `I don't know` + where to check);
- let an LLM decide an age limit, interval, cantonal permission or insurance rule;
- recommend or name a brand or product as preferred;
- make a diagnosis or a referral decision beyond "a doctor is needed for this case";
- store personal data, or use data other than the fictional data provided;
- give a different answer in FR than in DE;
- answer without a source citation (document + version + date + passage).

---

## 9. Engineering Guidance for Agents (derived)

> This section turns the case into architecture rules. It is **not** part of the official case text. Where it conflicts with Sections 1–8, Sections 1–8 win.

### 9.1 Architecture principle: deterministic core, LLM at the edges
```
            ┌──────────────────────────────────────────────┐
 booklet ──▶│ OCR / vision extraction (LLM allowed)        │──▶ structured history (editable by pharmacist)
            └──────────────────────────────────────────────┘
 intake  ──▶ follow-up question engine (rule-driven: which facts are still missing?)
                              │
                              ▼
            ┌──────────────────────────────────────────────┐
            │ RULE ENGINE (deterministic, versioned)       │
            │  • BAG schedule rules (age, intervals, risk) │
            │  • cantonal permission table (26 × 8)        │
            │  • insurance / reimbursement rules           │
            │  • doctor-needed triggers                    │
            │  → every rule carries a source reference     │
            └──────────────────────────────────────────────┘
                              │ structured result + trace
                              ▼
 rendering (LLM allowed ONLY to phrase, never to decide):
   pharmacist view · "Show calculation" · patient explainer DE/FR(/EN/IT)
```

### 9.2 Rule representation
- Store rules as **data** (YAML/JSON) or typed code, never as prompts.
- Every rule needs: `id`, `vaccine`, `condition`, `effect`, `source_doc_id`, `source_version`, `source_date`, `source_passage` (verbatim), `canton` (if cantonal).
- Cantonal conflicts: **do not pick one silently.** Show both sources, flag the conflict, and use the **conservative outcome** (e.g. "doctor needed / check with cantonal pharmacist office") unless a documented precedence rule exists. Documented precedence rules exist (see 5.2): official document > cantonal table, and cantonal text > pharmaSuisse. Apply them, but still show the overridden source and flag the difference.
- Unknown or missing input → result `INFO_MISSING` / `I don't know`, plus where to check.

### 9.3 Suggested output contract (per vaccine)
```json
{
  "vaccine": "tbe",
  "status": "BOOSTER_DUE | UP_TO_DATE | CATCH_UP_NEEDED | INFO_MISSING",
  "due": true,
  "next_dose_date": "2027-03-01",
  "pharmacy_allowed": "YES | FOLLOW_UP_DOSES_ONLY | NO_DOCTOR_NEEDED | UNKNOWN",
  "canton_source_status": "Confirmed (pharmaSuisse only)",
  "okp_covered": "YES | NO_MEDICAL_ORDER_NEEDED | UNKNOWN",
  "reason_codes": ["age>=X", "last_dose+interval"],
  "calculation_trace": ["last dose 2017-03-01 (booklet, p.2)", "+10y interval (rule TBE-03)", "= 2027-03-01"],
  "sources": [
    {"doc": "BAG Schweizerischer Impfplan", "version": "…", "date": "…", "passage": "…"},
    {"doc": "Cantonal table", "canton": "ZH", "row": "…", "source": "…"}
  ],
  "doctor_needed_flags": ["pregnancy"],
  "confidence_note": null
}
```
*(Values above are placeholders, not real medical rules. Take every interval and age limit from the provided documents.)*

### 9.4 Doctor-needed triggers (minimum set from the case)
- Pregnancy
- Immunodeficiency
- Unknown vaccination status
- Live vaccines (especially first dose)
- Post-exposure vaccinations (except tetanus prophylaxis after injury with complete basic immunisation)
- Catch-up of basic immunisation against diphtheria, tetanus and/or polio
- Mpox
- Cantonal permission `Not in cantonal list`, or `Follow-up doses only` when this would be the first dose
- The canton's general conditions not met (sheet *Cantons*, e.g. not "healthy", pregnant, under min. age)
- Any case the provided rules mark as needing a prescription or medical assessment

*(Federal list from sheet National_2027 / D03. Strictly it defines when a medical order is needed for **OKP cost coverage**; keep "may the pharmacy give it" (canton) and "does OKP pay" (federal) as separate outputs.)*

### 9.5 Booklet reader
- Extraction output must be **editable** before it feeds the rule engine (the pharmacist confirms or corrects it).
- Give each extracted entry a **legibility/confidence flag**. A low-confidence date is treated as missing, not guessed.
- Separate "vaccine not found in booklet" from "booklet unreadable".
- Test set: `Booklets/` (B1–B11 without B6, R1–R2; 28 page images). Entries are in **DE, FR and IT (B7)**, so the reader must handle all three languages.
- Two layouts: the booklet (one page per vaccine, name right of the date) and the BAG grid form (B8, B10, R1, R2: personal data on the same sheet, name left of the date, an X per component, date stamps like '12. MRZ. 2024', sometimes two dates in one cell).
- Compute status against the booklets' **reference date 05.12.2026**, not the system clock, when testing and demoing.

### 9.6 Multilingual
- Generate DE and FR from the **same structured result**. Translate the wording only, never re-reason.
- Test: same input → identical status, dates, permissions and sources in DE and FR.

### 9.7 Testing priorities
1. Golden test cases per mandatory vaccine (all 8) × edge ages × several cantons (including conflicting ones, `Follow-up doses only` and `pharmaSuisse only` cantons).
2. "I don't know" cases (missing data, missing canton entry, conflicts).
3. Doctor-needed triggers.
4. DE/FR parity.
5. End-to-end latency ≤ 30 s (hard cap 60 s), including the booklet upload.

### 9.8 Demo script checklist
- [ ] Live counter scenario: intake → follow-ups → answer in < 30 s
- [ ] Booklet photo → extracted list → per-vaccine status → pharmacist correction
- [ ] "Show calculation" for ≥ 2 vaccines
- [ ] Source panel (passage + doc + version + date)
- [ ] One conflicting-canton case and one "I don't know" case
- [ ] Doctor-needed case (e.g. pregnancy)
- [ ] Same case switched DE ↔ FR
- [ ] Short slide on rule maintenance and deployment (how updates to BAG/cantonal rules flow in)

---

## 10. Open Items / To Confirm at Kick-off
- [x] Final list of vaccines in scope → 8 vaccines (see §3), from the cantonal table README
- [x] File names and paths of the provided data → see §5.1 (`Data/`, `Booklets/`)
- [x] Case assignment for the team → assigned (data pack received)
- [ ] Pitch logistics (pitch length, submission format, deadline): not yet recorded here
