# Design spec: "Red Clinical" interface (v2, restrained Swiss)

Pharmacy vaccination check, style **Red**. This file describes how the interface looks and behaves, so an agent can rebuild it in any technology. It contains no code from the original page.

**What changed from v1:** the red header band is gone. The page is now white, black and grey, with red used only as a few small accents. Selected states are black, verdicts are shown by a thin coloured edge instead of tinted backgrounds, and corners stay square.

---

## 1. Character

- Traditional Swiss graphic style: **black, white, one red**. Calm, focused, professional.
- Mostly black text on white with grey lines. **Red appears in a few small places only** (see the list in §2).
- Square corners, thin lines, clear grid, no decoration: no shadows, no gradients, no rounded corners, no illustrations, no emoji.
- Nothing should catch the eye except the content the pharmacist must read: the questions and the verdict.

---

## 2. Colour tokens

| Token | Hex | Used for |
|---|---|---|
| `page-bg` | `#F7F7F7` | Page background behind the cards |
| `paper` | `#FFFFFF` | Header, cards, inputs, buttons |
| `ink` | `#111111` | Text, header bottom rule, **selected states**, button outlines, focus |
| `text-secondary` | `#555555` | Field labels |
| `muted` | `#666666` | Subtitle, hints, explanations |
| `faint` | `#888888` | Small print, "i" info icon |
| `line` | `#E5E5E5` | Card borders and dividers |
| `line-soft` | `#EEEEEE` | Dividers between questions |
| `control-border` | `#CFCFCF` | Inputs, selects, segmented buttons, switchers |
| `hover` | `#F4F4F4` | Hover on rows/buttons, selected list item |
| `empty-bg` | `#FAFAFA` | Empty-state boxes |
| `swiss-red` | `#C8102E` | Accent only, see below |
| `ok` | `#2F6B4F` | "Pharmacy may vaccinate" (edge + small text + ✓) |
| `no` | `#B3122B` | "Refer to a doctor" (edge + small text + ✕) |
| `check` | `#8A5A00` | "Check before vaccinating" (edge + small text + !) |
| `waiting` | `#BDBDBD` | Verdict edge before all answers are given |

**Red is allowed only in these places:**
1. a 4 px band across the very top of the page;
2. a 14 × 14 px solid square before the page title;
3. the step numbers "1" and "2";
4. a 3 px marker on the left of the selected vaccine in the list;
5. the underline of the "Canton source" link;
6. the "refused" verdict edge and ✕ icons.

Everything else is black, white or grey.

---

## 3. Typography

- **Font:** Archivo (Google Fonts). Fallbacks: IBM Plex Sans, system-ui, sans-serif. (Any neo-grotesk such as Helvetica Neue or Inter fits the style.)
- **Base:** 15 px, line height 1.5, colour `ink`.

| Element | Size | Weight | Colour |
|---|---|---|---|
| Page title | 22–28 px (fluid) | 700 | `ink`, letter spacing −0.01 em |
| Subtitle | 14 px | 400 | `muted` |
| Section title | 16 px | 700 | `ink` |
| Step number | 16 px | 700 | `swiss-red` (plain number, no box) |
| Field label | 13 px | 600 | `text-secondary` |
| Hint under field | 12 px | 400 | `muted` |
| Question | 15 px | 600 | `ink` |
| Question explanation | 13 px | 400 | `muted` |
| Verdict kicker | 13 px | 600 | state colour (`ok` / `check` / `no`) |
| Verdict title | 22 px | 700 | **`ink`** (always black) |
| Result rows | 14 px | 400 | `ink` |
| Small print | 12 px | 400 | `faint` |

Sentence case everywhere. No all-caps, no letter-spaced labels.

---

## 4. Shape, lines, spacing

- **Corner radius:** 0 on everything.
- **Borders:** 1 px. Exceptions: 4 px red band at the top of the page; 4 px coloured left edge on the verdict card.
- **Shadows:** none (only the paper preview of the patient sheet has a faint one).
- **Spacing scale (px):** 4 · 6 · 10 · 12 · 14 · 16 · 18 · 20 · 22.
- **Control height:** 42 px (inputs, selects, segmented buttons, buttons); 36 px for the language/style switchers.
- **Page side padding:** max(4 % of viewport width, 16 px).

---

## 5. Layout

```
▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀ 4 px red band (full width) ▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀▀
  ■ Can this pharmacy vaccinate?                       [EN|DE|FR|IT]
    Subtitle in grey                                   [style switcher]
                                                       small print
──────────────────────── 1 px black rule ─────────────────────────────────

  ┌──────────── FORM CARD (≈ 58 %) ──────────┐  ┃┌─── VERDICT CARD (≈ 42 %) ──┐
  │ 1  Patient and vaccine                   │  ┃│ Do not vaccinate here (red) │
  │  Vaccine [type-ahead]   Canton [select]  │  ┃│ Refer to a doctor (black)   │
  │  Age [number]           Sex [F|M|Other]  │  ┃│─────────────────────────────│
  │──────────────────────────────────────────│  ┃│ Vaccine / Canton / Patient  │
  │ 2  Canton questions          n questions │  ┃│ ✕ / ✓ / ! / i result rows   │
  │  Question                                │  ┃│ ▸ Canton source (link)      │
  │  explanation                             │  ┃│ Patient sheet (A5) [EN][Print]│
  │  [Yes|No|Not sure]                       │  ┃│ ┌ white A5 paper preview ┐  │
  └──────────────────────────────────────────┘  ┃│ └────────────────────────┘  │
                                                ┃│               [New patient] │
                                       4 px state└─────────────────────────────┘
                                       colour edge
```

- Content max width **1240 px**, centred, 20 px gap between cards, column ratio **1.15 : 0.85**.
- Verdict card is **sticky** (20 px from top) on wide screens.
- Form fields in a **2-column grid** (gap 14 × 16 px).

### Responsive

| Width | Behaviour |
|---|---|
| > 860 px | Two columns, verdict card sticky |
| ≤ 860 px | One column: header → form → verdict; not sticky |
| ≤ 520 px | Form fields in one column; switchers wrap |

Nothing may scroll sideways at 360 px.

---

## 6. Components

### 6.1 Page top and header
- 4 px `swiss-red` band across the full width at the very top.
- Header: white background, padding 20 px top/bottom, **1 px `ink` bottom rule**.
- Title preceded by a **14 × 14 px solid red square** (12 px gap). No cross or other symbol: a red cross on white is the protected Red Cross emblem, a white cross on red is the Swiss flag.
- Subtitle in `muted`, max ~62 characters per line.
- Right side (wraps under the title on narrow screens): language switcher, style switcher, small print in `faint`.

### 6.2 Language and style switchers
- Joined text buttons inside one rectangle, 1 px `control-border`, square corners, 36 px high.
- Unselected: white, text `#444`.
- Selected: **solid `ink` background, white text, weight 600**.

### 6.3 Cards
- White, 1 px `line`, square corners, no shadow.
- Form card padding: 6 px top, 22 px sides, 10 px bottom. Sections separated by 1 px `line` (18 px top / 22 px bottom padding).

### 6.4 Section title
- Plain red step number ("1", "2") — no box, no circle — then 10 px gap, then the title (16 px, 700).
- Optional counter on the far right ("6 questions"), 13 px, `muted`.

### 6.5 Inputs and selects
- 42 px, 8 × 11 px padding, white, 1 px `control-border`, square corners, 16 px text.
- Focus: border turns `ink`. No coloured glow.

### 6.6 Vaccine type-ahead
- List directly under the field: 1 px `control-border`, white, max ~200 px high.
- Items 8 × 11 px padding, min 36 px. Hover / keyboard-active: `hover`.
- Single remaining match (auto-selected): `hover` background, weight 700, **3 px red marker on the left edge**, small "selected" tag.
- Hint line (12 px, `muted`): "Type to narrow the list." / "3 matches – keep typing" / "Selected: Influenza".

### 6.7 Segmented buttons (Sex; Yes / No / Not sure)
- Joined, shared 1 px `control-border`, 42 px high, 8 × 16 px padding, weight 500.
- Unselected: white, `ink` text; hover `hover`.
- **Selected: solid `ink` background and border, white text.** (Not red.)

### 6.8 Question block
- Question (15 px, 600) → explanation (13 px, `muted`) → segmented buttons (10 px below).
- Separated by 1 px `line-soft`, 14 px vertical padding.

### 6.9 Empty state
- `empty-bg`, 1 px `line`, square corners, 14 px padding, 14 px `muted` text.

### 6.10 Verdict card
- White card, 1 px `line`, plus a **4 px left edge** whose colour shows the state. The header is never tinted.

| State | Left edge | Kicker (13 px, coloured) | Title (22 px, black) |
|---|---|---|---|
| Waiting / incomplete | `waiting` | "Result" / "Incomplete" (`muted`) | "Waiting for input" / "3 answers missing" |
| Allowed | `ok` | "Allowed" | "Pharmacy may vaccinate" |
| Check | `check` | "Allowed, with checks" | "Check before vaccinating" |
| Refused | `no` | "Do not vaccinate here" | "Refer to a doctor" |

- Header padding 18 × 22 px, then 1 px `line`.
- Body (16 × 22 px):
  1. **Summary:** labels in `muted`, values weight 600.
  2. **Result rows:** 20 px icon column + text, 9 px padding, 1 px `line-soft` between rows. Glyph icons: ✓ `ok`, ✕ `no`, ! `check`, i `faint`.
  3. **"Canton source and original text":** black text, **underlined in red** (offset 3 px); expands to grey text; links black.
  4. **Patient sheet** (6.11).
  5. **"New patient"** button, right-aligned.

### 6.11 Patient sheet (A4)
- Row: "Patient sheet (A4)" (600) left; language select + **Print sheet** button right.
- Paper preview independent of the theme: white, `#111` text, Arial, 1 px light grey border, faint paper shadow, A4 proportions (210 : 297), centred.
- Content: title, date, Vaccine / Canton / Age, bordered verdict box, "Why", "Alternatives" or "Next step", stamp and signature lines (the pharmacist's name, bold, under the signature line), footer.
- Pharmacist's name: required text field above the language selects; remembered in the browser across patients.
- Note under the preview: 12 px, `muted`.
- Print / PDF export: only the sheet, A4 portrait, 15 mm top, 18 mm sides, 14 mm bottom; body 10 pt. One page per language.

### 6.12 Buttons
- 42 px high, 8 × 18 px padding, white, **1 px `ink` border, `ink` text**, weight 600, square corners.
- Hover: **solid `ink`, white text**.
- Disabled: 45 % opacity, not-allowed cursor.

---

## 7. States and interaction

- **Keyboard focus:** 2 px `ink` outline, 2 px offset, on every interactive element.
- **Hover:** background change only; never move or resize.
- **Motion:** none. Respect "reduce motion".
- **Targets:** ≥ 36 px (switchers), ≥ 42 px (everything else).
- The verdict updates live; there is no submit button.

---

## 8. Rules for anyone extending this design

**Do**
- Default to black, white and grey; add red only in the six places listed in §2.
- Use black for every selected or active state.
- Show the verdict state with the left edge, the kicker text and the icon — keep the title black.
- Keep corners square and lines 1 px.
- Keep the printed sheet black-on-white.

**Don't**
- Fill large areas with red (no red header, no red buttons, no red backgrounds).
- Tint whole panels green, amber or red.
- Add rounded corners, shadows, gradients or emoji.
- Use a cross (red on white or white on red) anywhere.
- Use all-caps or letter-spaced labels.
