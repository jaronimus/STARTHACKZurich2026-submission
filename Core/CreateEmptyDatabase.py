import sqlite3
from pathlib import Path

# Resolved from this file's location, so the script works from any folder
DB_PATH = Path(__file__).resolve().parent.parent / "Databases" / "vaccines.db"
DB_PATH.parent.mkdir(exist_ok=True)

conn = sqlite3.connect(DB_PATH)   # creates the file if it doesn't exist
conn.execute("PRAGMA foreign_keys = ON")  # off by default in SQLite

# Note: IF NOT EXISTS leaves existing tables unchanged.
# After editing the schema, delete vaccines.db and run this script again.
conn.executescript("""
    -- Every document a rule can cite. 'D..' = data pack, 'C-ZH' = text of a canton
    CREATE TABLE IF NOT EXISTS sources (
        id         TEXT PRIMARY KEY,
        title      TEXT NOT NULL,
        publisher  TEXT,                    -- NULL for cantonal texts
        version    TEXT NOT NULL,           -- free text: date and/or version
        url        TEXT NOT NULL
    );

    CREATE TABLE IF NOT EXISTS vaccines (
        id    INTEGER PRIMARY KEY,
        name  TEXT NOT NULL UNIQUE
    );

    CREATE TABLE IF NOT EXISTS cantons (
        id    INTEGER PRIMARY KEY,
        code  TEXT NOT NULL UNIQUE,   -- e.g. 'ZH'
        name  TEXT NOT NULL UNIQUE,
        general_conditions  TEXT NOT NULL,
        source_id     TEXT NOT NULL REFERENCES sources(id),
        second_check  TEXT NOT NULL,        -- how the canton was cross-checked
        status        TEXT NOT NULL,
        -- Word-for-word quote from the cantonal text. NULL: pharmaSuisse only
        passage           TEXT,
        passage_language  TEXT CHECK (passage_language IN ('de', 'fr', 'it')),
        passage_page      INTEGER,          -- page of the PDF, NULL for web pages
        passage_version   TEXT,             -- NULL unless quoted from another version than the
        passage_url       TEXT              -- one the cantonal table cites (then both are set)
    );

    -- One row per canton: its general conditions broken down into criteria.
    -- 'Not mentioned' = the cantonal text does not name it (does NOT mean allowed).
    -- 'Assumed ...'   = no cantonal text checked, pharmaSuisse only.
    CREATE TABLE IF NOT EXISTS canton_conditions (
        canton_id   INTEGER PRIMARY KEY REFERENCES cantons(id),
        profile     TEXT NOT NULL,          -- group of similar cantons, e.g. '5 – Age only ...'
        general_min_age  INTEGER NOT NULL,  -- vaccine-specific ages are in vaccine_rules
        age_wording      TEXT NOT NULL,
        healthy_requirement  TEXT NOT NULL CHECK (healthy_requirement IN
            ('Yes, explicit', 'Assumed (not verified)', 'Not mentioned')),
        no_particular_risk  TEXT NOT NULL CHECK (no_particular_risk IN
            ('Yes', 'Yes (vaccination risk)', 'Yes (vaccine-specific risk)', 'Yes (risk of side effects)', 'Not mentioned')),
        pregnancy  TEXT NOT NULL CHECK (pregnancy IN
            ('Excluded', 'Excluded unless prescribed', 'Excluded (named as a risk)', 'Assumed excluded (not verified)', 'Not mentioned')),
        contraindication  TEXT NOT NULL CHECK (contraindication IN
            ('Excluded', 'Assumed (not verified)', 'Not mentioned')),
        immunodeficiency  TEXT NOT NULL CHECK (immunodeficiency IN
            ('Excluded', 'Shingles: immunocompetent only', 'Assumed (not verified)', 'Not mentioned')),
        autoimmune_disease  TEXT NOT NULL CHECK (autoimmune_disease IN
            ('Excluded', 'Assumed (not verified)', 'Not mentioned')),
        live_vaccines  TEXT NOT NULL CHECK (live_vaccines IN
            ('Excluded', 'Excluded (non-live only)', 'Shingles: non-live only', 'Not mentioned')),
        off_label_use  TEXT NOT NULL CHECK (off_label_use IN
            ('Excluded', 'Not mentioned')),
        vaccine_list_basis        TEXT NOT NULL,
        first_followup_doses      TEXT NOT NULL,
        combination_vaccines      TEXT NOT NULL,
        special_permit            TEXT NOT NULL,
        payment_prescription      TEXT NOT NULL,
        vaccine_exceptions        TEXT,     -- NULL if none
        source_reliability        TEXT NOT NULL,
        source_date               TEXT NOT NULL   -- free text
    );

    -- May a pharmacy give this vaccine in this canton? One row per canton and vaccine.
    CREATE TABLE IF NOT EXISTS cantonal_permissions (
        canton_id   INTEGER NOT NULL REFERENCES cantons(id),
        vaccine_id  INTEGER NOT NULL REFERENCES vaccines(id),
        pharmacy_allowance  TEXT NOT NULL CHECK (pharmacy_allowance IN
            ('Allowed', 'Not in cantonal list', 'Follow-up doses only')),
        -- Combination with polio (dTpa-IPV), from pharmaSuisse. NULL for other vaccines
        polio_allowance  TEXT CHECK (polio_allowance IN
            ('Allowed', 'Not in cantonal list', 'Follow-up doses only')),
        prescription_required  TEXT NOT NULL CHECK (prescription_required IN
            ('no', 'first_dose', 'yes')),   -- 'no' still depends on canton_conditions and doctor_order_rules
        minimum_age  INTEGER,               -- NULL if the table gives none
        note         TEXT,                  -- vaccine-specific note, NULL if none
        status       TEXT NOT NULL,         -- how well the rule is confirmed
        -- pharmaSuisse overview (source D04). If it differs, the sources contradict each other
        pharmasuisse_allowance  TEXT NOT NULL CHECK (pharmasuisse_allowance IN
            ('Allowed', 'Not in cantonal list', 'Follow-up doses only')),
        source_id    TEXT NOT NULL REFERENCES sources(id),
        PRIMARY KEY (canton_id, vaccine_id)
    );

    -- Does basic insurance pay? (Art. 12a KLV, same in every canton)
    CREATE TABLE IF NOT EXISTS coverage_rules (
        id           INTEGER PRIMARY KEY,   -- id from the CSV
        vaccine_id   INTEGER REFERENCES vaccines(id),  -- NULL: all vaccines, or not in vaccines
        section      TEXT NOT NULL,         -- text, so '4.10' stays different from '4.1'
        klv_vaccine  TEXT NOT NULL,         -- CSV name, or 'All vaccines'
        rule_type    TEXT NOT NULL CHECK (rule_type IN
            ('General rule', 'Definition', 'Definition (age)', 'Note', 'Specific limitation',
             'All persons / age-based', 'Increased risk', 'Post-exposure')),
        applies_to        TEXT NOT NULL,
        rule_or_schedule  TEXT NOT NULL,
        -- Who the indication is for, read from applies_to. Only for indications of vaccines
        -- in vaccines, and for persons from 16 years. NULL = no condition.
        -- Ages in full years, limits included. Earlier doses are NOT covered here.
        min_age      INTEGER,
        max_age      INTEGER,
        risk_group   TEXT,                  -- same names as in schedule_rules where possible
        source_id    TEXT NOT NULL REFERENCES sources(id),
        page         TEXT NOT NULL,         -- can be a range, e.g. '7-8'
        passage      TEXT NOT NULL          -- original German text; ' | ' separates table cells
    );

    -- Insurance pays a pharmacy vaccination only with a doctor's order in these cases
    CREATE TABLE IF NOT EXISTS doctor_order_rules (
        id                 INTEGER PRIMARY KEY,
        trigger_condition  TEXT NOT NULL,
        exception          TEXT,            -- NULL if none
        source_id  TEXT NOT NULL REFERENCES sources(id),
        page       INTEGER NOT NULL,
        passage    TEXT NOT NULL            -- original German text
    );

    -- Is the person due, and when? Recommendations for persons from 16 years.
    -- How to read it, separately for each component:
    --   1. Go through the rules by priority. The FIRST rule whose conditions all fit applies.
    --      NULL = no condition. If a needed fact is unknown, ask for it; do not skip the rule.
    --   2. Due date = last dose + interval_months, but not before the birthday of min_age.
    --      No interval or no earlier dose = due now.
    --   3. If the person is older than max_age on that date, the rule no longer applies:
    --      check again as of the birthday after max_age.
    --   4. No rule fits = the sources give no recommendation for this person.
    CREATE TABLE IF NOT EXISTS schedule_rules (
        id          TEXT PRIMARY KEY,       -- e.g. 'TBE-04'
        vaccine_id  INTEGER NOT NULL REFERENCES vaccines(id),
        component   TEXT NOT NULL,          -- part with its own schedule, e.g. 'Pertussis'
        priority    INTEGER NOT NULL,
        action      TEXT NOT NULL CHECK (action IN
            ('Primary', 'Booster', 'Catch-up', 'Optional', 'Complete', 'Doctor decides')),

        -- conditions (ages in full years, limits included)
        risk_group  TEXT,                   -- NULL = everyone
        min_age     INTEGER NOT NULL,
        max_age     INTEGER,
        min_doses   INTEGER,                -- doses already received
        max_doses   INTEGER,
        first_dose_min_age  INTEGER,
        first_dose_max_age  INTEGER,
        last_dose_min_age   INTEGER,
        last_dose_max_age   INTEGER,
        previous_product    TEXT,
        -- at least min_later_doses of the earlier doses were given at later_doses_from_age or older
        -- (e.g. polio: 4 doses, 2 of them after the first year of life)
        min_later_doses       INTEGER,
        later_doses_from_age  INTEGER,

        -- result
        doses_due            INTEGER,       -- doses still missing, NULL if it depends or none
        interval_months      INTEGER,       -- since the last dose
        interval_max_months  INTEGER,
        annual      INTEGER NOT NULL CHECK (annual IN (0, 1)),  -- 1 = one dose every autumn/winter
        note        TEXT,
        conflict    TEXT,                   -- what another source says instead; NULL if none

        source_id   TEXT NOT NULL REFERENCES sources(id),
        page        INTEGER NOT NULL,       -- page of the PDF
        passage     TEXT NOT NULL,          -- original German text
        UNIQUE (component, priority)
    );

    -- May several vaccines be given at the same visit? (plan chapter 5a, RSV bulletin)
    CREATE TABLE IF NOT EXISTS coadministration_rules (
        id          TEXT PRIMARY KEY,       -- e.g. 'CO-01'
        applies_to  TEXT NOT NULL,
        same_day    TEXT NOT NULL CHECK (same_day IN ('Yes', 'No')),
        min_interval_weeks  INTEGER,        -- if not the same day; NULL = no interval needed
        note        TEXT NOT NULL,          -- what the pharmacist must observe
        source_id   TEXT NOT NULL REFERENCES sources(id),
        page        INTEGER NOT NULL,
        passage     TEXT NOT NULL           -- original German text
    );

    -- What is in each vaccine product (Unisanté 'Composition des vaccins').
    -- Used to find products a person with an allergy must not get.
    -- One row per line of the source; a line can name several products (product_names).
    CREATE TABLE IF NOT EXISTS products (
        id            INTEGER PRIMARY KEY,  -- id from the JSON
        manufacturer  TEXT NOT NULL,
        disease_fr    TEXT NOT NULL,        -- as in the source, e.g. 'DTPa-IPV'
        vaccine_type  TEXT NOT NULL CHECK (vaccine_type IN ('inactivated', 'live', 'mrna')),
        source_id     TEXT NOT NULL REFERENCES sources(id),
        page          INTEGER NOT NULL
    );

    CREATE TABLE IF NOT EXISTS product_names (
        name        TEXT PRIMARY KEY,       -- e.g. 'Boostrix Polio'
        product_id  INTEGER NOT NULL REFERENCES products(id)
    );

    -- Antibiotics and excipients by their source code (e.g. 'N' = neomycin), plus the
    -- source's yes/no columns: ALU aluminium, GEL gelatin, EGG avian (egg) protein,
    -- LAC-D lactose, LATEX latex in the syringe cap.
    CREATE TABLE IF NOT EXISTS ingredients (
        code     TEXT PRIMARY KEY,
        name_fr  TEXT NOT NULL,
        name_en  TEXT NOT NULL,
        kind     TEXT NOT NULL CHECK (kind IN ('antibiotic', 'excipient', 'allergen'))
    );

    -- A row = the source marks the ingredient as present ('+'). No row does NOT prove
    -- absence: the source lists what the product information names.
    CREATE TABLE IF NOT EXISTS product_ingredients (
        product_id       INTEGER NOT NULL REFERENCES products(id),
        ingredient_code  TEXT NOT NULL REFERENCES ingredients(code),
        PRIMARY KEY (product_id, ingredient_code)
    );

    -- Which schedule_rules.component a product can be given for. Products for children
    -- only (with Hib or hepatitis B) and vaccines not in schedule_rules have no row.
    CREATE TABLE IF NOT EXISTS product_components (
        product_id  INTEGER NOT NULL REFERENCES products(id),
        component   TEXT NOT NULL,          -- schedule_rules.component
        PRIMARY KEY (product_id, component)
    );
""")

conn.commit()
conn.close()
