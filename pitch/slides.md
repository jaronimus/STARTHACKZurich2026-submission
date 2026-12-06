---
theme: default
title: Vaccine Navigator
info: Pitch for the GSK case "The Trusted Vaccine Navigator", START Hack League Zürich 2026
colorSchema: light
aspectRatio: 16/9
canvasWidth: 980
transition: none
fonts:
  sans: Archivo
  mono: IBM Plex Mono
drawings:
  persist: false
layout: default
class: opening
---

<Roulette />

<!--
[0:00, 18 s] The wheel starts by itself. "Imagine your pharmacy decided like this. Which vaccine? Which canton?
How old? Pregnant? The house decides." Click on while it is still funny.
-->

---
class: cover
---

# <span class="square"></span>Healthcare shouldn’t be gambling.

<p class="lead">Vaccine Navigator: a <b>deterministic</b> system.<br>Same facts, same answer, with its source.</p>

<p class="fine">From 1 January 2027, Swiss pharmacists may vaccinate. 26 cantons with their own rules, 8 vaccines, a handwritten booklet.<br>GSK case “The Trusted Vaccine Navigator” · START Hack League Zürich 2026 · Hackathon prototype, not a medical device.</p>

<!--
[0:18, 12 s] Healthcare shouldn't be gambling. From January pharmacists may vaccinate, with 26 sets of cantonal rules
and a paper booklet. So we built a deterministic system.
-->

---

# Deterministic by design

<div class="cols three">
<div class="card"><h3>Algorithm decides</h3>Due, permission and insurance come from explicit rules. <b>Deterministic:</b> same input and date, same answer.</div>
<div class="card"><h3>Human judges</h3>Anything unreadable goes to the pharmacist. The pharmacist checks the record and decides.</div>
<div class="card"><h3>AI assists, optionally</h3>It looks up in <b>our</b> database and phrases. It never decides and has no web access.</div>
</div>

**No local language model, on purpose:** no AI hardware to buy, so lower cost and easier adoption. Reading photos uses small OCR models on a normal CPU. The assistant calls an external API, and the tool works fully without it.

<p class="fine">Every answer names its sources · DE, FR, IT, EN · brand-neutral · no patient data stored</p>

<!--
[0:30, 28 s] Algorithm first. Every decision is code with explicit rules: same input, same answer, never a spin.
Unclear things go to a trained professional. AI is an optional helper that never decides and never researches on its own. Believe it or not
No local language model, so a pharmacy needs no special hardware.
-->

---

# Live run, prerecorded

<SlidevVideo class="demo-video" controls autoplay muted autoreset="slide" poster="/demo-poster.png">
  <source src="/demo.mp4" type="video/mp4" />
</SlidevVideo>

<p class="fine">Scripted run with Pamii, fictional booklet B3. Waits shortened and labelled; same-visit box hidden.</p>

<!--
[0:58, 97 s] Start talking as the video starts. Follow the captions:
booklet photos, unsure dates stay empty, pharmacist corrects, check,
calculation and original passage, polio needs a doctor, 1968 tetanus: no guess.
Then Pamii: patient data is blocked, a sourced answer, sharing is opt-in
and the model only sees placeholders. Finally German, French, handout.
-->

---

# The human stays in the loop

```mermaid {scale: 0.68}
flowchart LR
  P[Photo] --> R[Two independent<br>OCR readings]
  R -->|agree| A[Pre-filled]
  R -->|unreadable or<br>disagree| U[Left empty]
  A --> H[Pharmacist checks<br>and completes]
  U --> H
  H --> E[Rule engine]
```

- **Unreadable text is judged by a human**, never filled in by AI
- Suggestions are shown, but not taken over
- Pre-filled entries need a check too: 3 of 184 were wrong in our tests
- Missing or conflicting facts: the tool asks, says **I don’t know** and where to check, or shows both sources
- Pregnancy, immunodeficiency, unknown status: **doctor needed**

<!--
[2:35, 30 s] If two readings disagree or the text is unreadable, the field stays empty and a human decides. The same for missing or conflicting rules: it asks, says it does not know, or shows both sources.
-->

---

# The external AI never gets the personal values

```mermaid {scale: 0.75}
sequenceDiagram
  participant S as Pharmacist's screen
  participant PC as Pharmacy computer
  participant AI as External LLM API
  S->>PC: Question (sharing allowed)
  PC->>AI: Only names: dateOfBirth, dose1.date
  AI->>PC: Tool call: check_current_person
  PC->>PC: Fill in real values, run rule engine
  PC->>AI: Result: nextDoseDate.Influenza
  AI->>PC: Next dose from {nextDoseDate.Influenza}
  PC->>S: Next dose from 15.10.2026
```

<p class="fine">Birth date, age, doses, allergies and risk answers are replaced. The canton and the engine’s verdicts (status, open questions, doctor reasons) are sent, so the model can answer.</p>

<!--
[3:05, 35 s] If the pharmacist allows it, the external model gets only names like dateOfBirth. It asks for a tool, our computer fills in the real values and runs the check, and only the result comes back, again with names. The real date appears only on the pharmacist's screen.
-->

---
layout: two-cols-header
---

# Pamii: typed patient data is blocked

::left::

- Name, date of birth, age, address, sex, AHV number, e-mail or phone: **not sent**
- Checked in the page and again in the server
- Requests to save personal data are refused
- A medical answer without a database lookup is refused

<p class="fine">Limits: detection is pattern-based and can miss things. The lookup rule does not prove that every sentence matches the result.</p>

::right::

<img src="/chat_blocked.png" class="shot" alt="Pamii refusing to send a question with a name and date of birth">

<!--
[3:40, 15 s] As you saw, if someone types patient data into Pamii, the question is not sent. Requests to save data are refused.
-->

---

# Easy to keep up to date

A standard SQLite database. A canton changes its rule:

```sql
UPDATE cantonal_permissions SET pharmacy_allowance = 'Allowed'
WHERE canton_id  = (SELECT id FROM cantons  WHERE code = 'NE')
  AND vaccine_id = (SELECT id FROM vaccines WHERE name = 'Pneumococcal');
```

- Takes effect in the engine without code changes; constraints reject invalid values
- For permanent changes, update the source files too: a rebuild replaces the tables
- **Prices update automatically:** a scheduled monthly job reads the official BAG list
- If its checks fail, the old price file stays

<p class="fine">Illustrative change, tested on a copy of the database.</p>

<!--
[3:55, 25 s] Rules are data, not code: one SQL statement changes a cantonal rule. And prices follow the official BAG list with a monthly job.
-->

---

# Where we stand

<div class="cols four">
<div class="card"><div class="big">122</div>of 184 entries read correctly</div>
<div class="card"><div class="big">46</div>flagged for the pharmacist</div>
<div class="card warn"><div class="big">3 + 13</div>wrong and missed</div>
<div class="card"><div class="big">131/132</div>correct status after the pharmacist completes the record</div>
</div>

**241 automated tests** pass. 12 test booklets: 10 fictional, 2 real anonymised forms.

**Next:** validation on new booklets, signed-off rule releases, a pilot in pharmacies.

<p class="fine">OCR thresholds were tuned on these photos. Three photos read in 8–12 s on our laptop after limiting OCR threads; earlier 54–79 s.</p>

<!--
[4:20, 25 s] On our test booklets, after the pharmacist completes the record, the status is right in 131 of 132 cases. We are honest: reading speed needs work. Next: new booklets and a pilot.
-->

---
class: cover
---

# <span class="square"></span>Algorithms decide. Humans judge.

<p class="lead">Sourced, deterministic, and honest when it doesn’t know.</p>

<p class="fine">Vaccine Navigator · Thank you. Questions?</p>

<!--
[4:45, 5 s] Thank you. Ends at 4:50.
-->

---
class: cover
---

# <span class="square"></span>Backup

<p class="lead">For questions</p>

---

# From 1 January 2027, the pharmacist has to decide

Trained pharmacists may give recommended vaccinations to people aged **16+**, mostly without a prescription.

<div class="cols three">
<div class="card"><div class="big">26</div>cantons, each with its own rules on what a pharmacy may give</div>
<div class="card"><div class="big">8</div>vaccines in scope, with age limits, intervals and risk groups across several official documents</div>
<div class="card"><div class="big">37 %</div>of people aged 65+ got a flu vaccine in winter 2023/24</div>
</div>

And the history is a **handwritten paper booklet**, often incomplete.

<p class="punch">A wrong answer is worse than no answer.</p>

---

# Architecture: deterministic core, one local process

```mermaid {scale: 0.68}
flowchart LR
  D[PDFs, cantonal XLSX,<br>rule CSVs] -->|build| DB[(vaccines.db)]
  P[Photos] -->|/api/scan| F[Reader and<br>editable form]
  F -->|/api/check| E[Rule engine<br>VaccineTree.py]
  DB -->|read-only| E
  E -->|/api/handout| H[Patient<br>templates]
  C[Chat, optional] -.->|tools| E
```

- One Python process on the pharmacy computer: standard-library HTTP server, one HTML page
- OCR is an optional package, ONNX models on the CPU
- The build stops on errors such as an unknown vaccine name
- **No language model** in the reader's decisions, the rules or the patient texts
- The database is opened with `mode=ro`; no patient data is written or logged

---

# Rules are data, each with its source

```text
id      component  prio  action   risk_group                        min_age  annual  source  page
INF-01  Influenza  1     Primary  Pregnant or gave birth in the     16       1       D01     25
                                  last 4 weeks
passage "Schwangere Frauen und Frauen, die in den letzten 4 Wochen entbunden haben"
```

| Table | Rows | Answers |
|---|---|---|
| `schedule_rules` | 70 | Due, and when? |
| `cantonal_permissions` | 208 | May a pharmacy in this canton give it? |
| `coverage_rules` | 172 | Does basic insurance pay? |
| `doctor_order_rules` | 7 | Is a doctor's order needed? |
| `coadministration_rules` | 4 | Same visit? |
| `products` | 48 | Which does an allergy rule out? |

<p class="fine">No RAG over PDFs. A rule change is a data change: edit, rebuild, run the tests.</p>

---

# Booklet reader: two independent readings

```mermaid {scale: 0.68}
flowchart LR
  A[Photo<br>check] --> B[Reader 1<br>PP-OCRv3]
  B --> D[Layout<br>parser]
  D --> V[Reader 2<br>PP-OCRv6]
  V -->|agree| OK[Accepted]
  V -->|else| U[Empty date +<br>suggestions]
```

- Two layout parsers: booklet (date first) and BAG certificate (X columns)
- Reader 2 sees only the cut-out date, never the first result
- Plausibility checks: real date, not in the future, not before birth, chronological order
- Certificate layout: vaccine name is cross-checked against the X marks
- Nothing is auto-corrected. A disagreement never gets a winner

---

# The engine: first matching rule wins

```python
def next_dose(rules, doses, birth_date, groups, today):      # rules sorted by priority
    when, unknown = today, []
    while True:
        rule = None
        for candidate in rules:
            if not fits(candidate, doses, birth_date, when):  # age, dose count, product ...
                continue
            answer = belongs(candidate["risk_group"], groups) # True / False / None
            if answer:
                rule = candidate
                break
            if answer is None and candidate["risk_group"] not in unknown:
                unknown.append(candidate["risk_group"])       # may become a question
        if rule is None:
            return None, None, [], unknown
        due, steps = due_date(rule, doses, birth_date, when, today)  # steps = "Show calculation"
        if due is None or rule["max_age"] is None or age_on(birth_date, due) <= rule["max_age"]:
            return rule, due, steps, unknown
        when = birthday(birth_date, rule["max_age"] + 1)      # too old by then: check again
```

<p class="fine">Core/VaccineTree.py. Each component (e.g. tetanus, pertussis, polio) is evaluated separately.</p>

---

# “Unknown” is not “no”

| Input | Meaning | Result |
|---|---|---|
| group `True` / `False` / absent | yes / no / not asked | absent may trigger a question |
| doses `[]` | documented: none given | rules apply |
| doses `None` | no documentation | `INFO_MISSING`, unknown status |
| date `None` | unreadable | `INFO_MISSING`, ask for the date |

A question is asked **only if a “yes” would change the status or the date**:

```python
while unknown:
    other = next_dose(rules, given, birth_date, {**groups, unknown[-1]: True}, today)
    if (get_status(other[0], other[1], given, today), other[1]) != (status, due):
        return result("INFO_MISSING", "Information missing", questions=unknown)
    unknown.pop()
```

---

# Three separate questions

<div class="cols three">
<div class="card"><h3>Is it due?</h3>Vaccination plan rules<br><br><code>UP_TO_DATE</code><br><code>BOOSTER_DUE</code><br><code>CATCH_UP_NEEDED</code><br><code>INFO_MISSING</code></div>
<div class="card"><h3>May we give it?</h3>Canton, doctor-order rules, health groups, allergies<br><br><code>YES</code><br><code>NO_DOCTOR_NEEDED</code><br>(a doctor is needed)<br><code>UNKNOWN</code></div>
<div class="card"><h3>Does insurance pay?</h3>Federal rules (KLV Art. 12a)<br><br><code>COVERED</code><br><code>NOT_COVERED</code><br><code>UNKNOWN</code></div>
</div>

- A dose that may not be due is **never** allowed: `INFO_MISSING` turns `YES` into `UNKNOWN`
- Canton and pharmaSuisse differ: both values are returned as a conflict (e.g. pneumococcal in Neuchâtel)
- Doctor needed here: the engine also lists cantons where a pharmacy could give it

---
layout: two-cols-header
---

# Traceable to the passage

::left::

- **Show calculation** is the engine’s own trace
- Document, version, page and original passage
- Cantonal word-for-word quotes for 20 of 26 cantons; a labelled summary otherwise
- The same structured result is rendered in DE, FR, IT and EN

::right::

<img src="/detail.png" class="shot" alt="Calculation and sources for the influenza booster">

---

# Guards against unsafe output

| Risk | Guard |
|---|---|
| Brand promotion in patient texts | Pre-written templates, plus a blocklist of brands and promotional words that fails the render |
| Contradicting results | Handout takes the cautious reading and warns the pharmacist |
