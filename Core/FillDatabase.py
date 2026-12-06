import csv
import json
import sqlite3
from pathlib import Path

import polars as pl

# Resolved from this file's location, so the script works from any folder
ROOT = Path(__file__).resolve().parent.parent
XLSX_PATH = ROOT / "Data" / "02_Cantonal_table.xlsx"
CLASSIFICATION_PATH = ROOT / "Data" / "Cantonal general conditions classification.xlsx"
SOURCES_PATH = ROOT / "Data" / "04_Sources_metadata.xlsx"
CANTON_PASSAGES_PATH = ROOT / "Data" / "Cantonal_passages.csv"
KLV_PATH = ROOT / "Data" / "Impfregeln_KLV_Art12a_2027.csv"
KLV_PASSAGES_PATH = ROOT / "Data" / "KLV_passages.csv"
KLV_CONDITIONS_PATH = ROOT / "Data" / "KLV_conditions.csv"
SCHEDULE_PATH = ROOT / "Data" / "Schedule_rules.csv"
DOCTOR_ORDER_PATH = ROOT / "Data" / "Doctor_order_rules.csv"
COADMINISTRATION_PATH = ROOT / "Data" / "Coadministration_rules.csv"
DB_PATH = ROOT / "Databases" / "vaccines.db"

# Excel text -> database value. An unknown text raises a KeyError on purpose.
PRESCRIPTION = {
    "No, if the canton's general conditions are met (see Cantons)": "no",
    "Yes for the first dose (doctor)": "first_dose",
    "Yes, doctor only": "yes",
}

# canton_conditions column -> Excel header. 'Canton name' and 'Original text' are
# not loaded: they are already in cantons (name, general_conditions).
CONDITIONS = {
    "profile": "Profile (group)",
    "general_min_age": "General min. age",
    "age_wording": "Age wording",
    "healthy_requirement": "'Healthy' requirement",
    "no_particular_risk": "'No particular risk'",
    "pregnancy": "Pregnancy",
    "contraindication": "Contraindication",
    "immunodeficiency": "Immunodeficiency / immunocompromised",
    "autoimmune_disease": "Autoimmune disease",
    "live_vaccines": "Live vaccines",
    "off_label_use": "Off-label use",
    "vaccine_list_basis": "Basis of vaccine list",
    "first_followup_doses": "First dose / follow-up doses",
    "combination_vaccines": "Combination vaccines",
    "special_permit": "Special permit required",
    "payment_prescription": "Payment / prescription",
    "vaccine_exceptions": "Vaccine-specific exceptions (Rules sheet)",
    "source_reliability": "Source reliability",
    "source_date": "Source date",
}

# Cantonal-table vaccine -> names used in the KLV CSV
KLV_NAMES = {
    "Influenza": ["Influenza"],
    "COVID-19": ["COVID-19"],
    "TBE (FSME)": ["Tick-borne encephalitis (FSME)"],
    "Herpes zoster (shingles)": ["Herpes zoster"],
    "Diphtheria-tetanus-pertussis booster (± polio)": [
        "Diphtheria and tetanus", "Pertussis", "Poliomyelitis",
    ],
    "Pneumococcal": ["Pneumococci"],
    "Meningococcal": ["Meningococci A, C, W, Y", "Meningococci B"],
    "RSV": ["RSV"],
}

# Combination with polio (dTpa-IPV), column IPV of the pharmaSuisse overview.
# Every canton not listed here is 'Allowed'.
DTP_VACCINE = "Diphtheria-tetanus-pertussis booster (± polio)"
POLIO_ALLOWANCE = {
    "FR": "Not in cantonal list",
    "GL": "Not in cantonal list",
    "VD": "Not in cantonal list",
    "GR": "Follow-up doses only",
}


# Vaccine composition (Unisanté). Source id is not in 04_Sources_metadata.xlsx
COMPOSITION_PATH = ROOT / "Data" / "unisante_vaccines.json"
COMPOSITION_SOURCE = "U01"

# disease_fr of the composition table -> schedule_rules.component it can be given for.
# Missing diseases are not in schedule_rules, or the products are for children only
# (combinations with Hib or hepatitis B), so they get no component on purpose.
COMPONENTS_OF_DISEASE = {
    "DTPa (Diphtérie, Tétanos, Coqueluche)": ["Diphtheria-tetanus", "Pertussis"],
    "DTPa-IPV": ["Diphtheria-tetanus", "Pertussis", "Poliomyelitis"],
    "DT + IPV": ["Diphtheria-tetanus", "Poliomyelitis"],
    "Grippe": ["Influenza"],
    "Covid-19": ["COVID-19"],
    "Encéphalite à tiques (TBE)": ["TBE (FSME)"],
    "Zona": ["Herpes zoster (shingles)"],
    "Pneumocoques": ["Pneumococcal"],
    "Méningocoques A, C, W-135, Y": ["Meningococci A, C, W, Y"],
    "Méningocoques B": ["Meningococci B"],
}

# Yes/no columns of the source -> ingredient code
ALLERGEN_COLUMNS = {
    "aluminium": ("ALU", "aluminium", "aluminium"),
    "gelatin": ("GEL", "gélatine", "gelatin"),
    "avian_protein": ("EGG", "protéines aviaires (œuf)", "avian (egg) protein"),
    "lactose": ("LAC-D", "lactose", "lactose"),
    "latex_syringe_cap": ("LATEX", "latex (capuchon de la seringue)", "latex (syringe cap)"),
}

# Source abbreviation -> English name. An unknown code raises a KeyError on purpose
INGREDIENT_EN = {
    "Alb": "bovine serum albumin", "AMP": "amphotericin B", "ATE": "tetanus toxoid",
    "Ba": "barium", "E": "ethanol", "F": "formaldehyde",
    "CTAB": "cetyltrimethylammonium bromide", "G": "gentamicin", "Glu": "glutaraldehyde",
    "H": "hydrocortisone", "K": "kanamycin", "LAC": "lactalbumin", "N": "neomycin",
    "P": "2-phenoxyethanol", "PGL": "polygeline", "Ph": "phenol", "Pol": "polymyxin",
    "Polsb": "polysorbate", "Pro": "protamine sulfate", "S": "streptomycin",
    "SAC": "sucrose, high dose (1073 mg)", "T": "tetracycline",
    "TH": "potassium thiocyanate", "Tro": "trometamol",
    "MRC": "residual MRC-5 cell components (traces of calf serum)",
}


def read_csv(path):
    # csv module keeps every value as text; utf-8-sig removes the BOM
    with path.open(encoding="utf-8-sig", newline="") as file:
        return [{k: v or None for k, v in row.items()} for row in csv.DictReader(file)]


def insert(table, rows):
    # Table and column names come from this file and the CSV headers; the schema
    # rejects unknown ones
    columns = list(rows[0])
    conn.executemany(
        f"INSERT INTO {table} ({', '.join(columns)}) "
        f"VALUES ({', '.join(':' + c for c in columns)})",
        rows,
    )


# openpyxl engine: the default engine needs the 'fastexcel' package
df = pl.read_excel(XLSX_PATH, sheet_name="Rules", engine="openpyxl")
cantons = pl.read_excel(XLSX_PATH, sheet_name="Cantons", engine="openpyxl")
classification = pl.read_excel(
    CLASSIFICATION_PATH, sheet_name="Classification", engine="openpyxl"
)

documents = pl.read_excel(SOURCES_PATH, sheet_name="Sources", engine="openpyxl")

klv_rows = read_csv(KLV_PATH)
klv_passages = {row["id"]: row["passage"] for row in read_csv(KLV_PASSAGES_PATH)}

# canton -> columns of its quote
canton_passages = {row["canton"]: {"passage": row["passage"], "passage_language": row["language"],
                                   "passage_page": row["page"], "passage_version": row["version"],
                                   "passage_url": row["url"]}
                   for row in read_csv(CANTON_PASSAGES_PATH)}
NO_PASSAGE = dict.fromkeys(("passage", "passage_language", "passage_page", "passage_version",
                            "passage_url"))

# A misspelled name would silently hide federal rules, so fail instead
unknown = {n for names in KLV_NAMES.values() for n in names} - {r["vaccine"] for r in klv_rows}
if unknown:
    raise ValueError(f"KLV_NAMES not found in the CSV: {unknown}")

# CSV name -> cantonal-table vaccine. Each CSV name belongs to at most one.
VACCINE_OF_KLV_NAME = {n: vaccine for vaccine, names in KLV_NAMES.items() for n in names}

# Age and risk group of every indication. A missing one would look like 'everyone', so fail
KLV_INDICATIONS = ("All persons / age-based", "Increased risk", "Post-exposure")
NO_CONDITIONS = {"min_age": None, "max_age": None, "risk_group": None}
klv_conditions = {row.pop("id"): row for row in read_csv(KLV_CONDITIONS_PATH)}
indication_ids = {r["id"] for r in klv_rows
                  if r["vaccine"] in VACCINE_OF_KLV_NAME and r["rule_type"] in KLV_INDICATIONS}
if indication_ids != set(klv_conditions):
    raise ValueError(f"KLV_conditions.csv does not match the KLV rules: "
                     f"{indication_ids ^ set(klv_conditions)}")

# mode=rw: fail if the database is missing (run CreateEmptyDatabase.py first)
conn = sqlite3.connect(f"{DB_PATH.as_uri()}?mode=rw", uri=True)
conn.execute("PRAGMA foreign_keys = ON")

composition = json.loads(COMPOSITION_PATH.read_text(encoding="utf-8"))
diseases = {product["disease_fr"] for product in composition["vaccines"]}
if set(COMPONENTS_OF_DISEASE) - diseases:   # a typo would hide every product of the disease
    raise ValueError(f"COMPONENTS_OF_DISEASE not found in the JSON: "
                     f"{set(COMPONENTS_OF_DISEASE) - diseases}")

TABLES = ("sources", "vaccines", "cantons", "canton_conditions", "cantonal_permissions",
          "coverage_rules", "doctor_order_rules", "schedule_rules", "coadministration_rules",
          "products", "product_names", "ingredients", "product_ingredients",
          "product_components")

# One transaction: commits if everything works, rolls back on any error
with conn:
    # Safe to run again: everything is replaced. Reversed, so references stay valid
    for table in reversed(TABLES):
        conn.execute(f"DELETE FROM {table}")

    # Official documents (D01, D02, ...), then one source per canton
    sources = [
        {"id": row["ID"], "title": row["Title"], "publisher": row["Publisher / author"],
         "version": row["Date / version"], "url": row["Source URL"]}
        for row in documents.iter_rows(named=True) if row["ID"].startswith("D")
    ]
    id_of_url = {source["url"]: source["id"] for source in sources}
    for row in cantons.iter_rows(named=True):
        if row["Source URL"] not in id_of_url:  # some cantons only have pharmaSuisse (D04)
            id_of_url[row["Source URL"]] = f"C-{row['Canton']}"
            sources.append({"id": f"C-{row['Canton']}", "title": row["Source"], "publisher": None,
                            "version": row["Source date"], "url": row["Source URL"]})
    meta = composition["source"]
    sources.append({"id": COMPOSITION_SOURCE, "title": meta["title"], "publisher": meta["publisher"],
                    "version": f"Version {meta['version']}, validated {meta['last_validation']}",
                    "url": meta["url"]})
    insert("sources", sources)

    # Every canton with its own text needs a quote, and only those can have one
    with_text = {row["Canton"] for row in cantons.iter_rows(named=True)
                 if id_of_url[row["Source URL"]].startswith("C-")}
    if with_text != set(canton_passages):
        raise ValueError(f"Cantonal_passages.csv does not match the cantonal texts: "
                         f"{with_text ^ set(canton_passages)}")

    insert("vaccines", [{"name": name} for name in df["Vaccine"].unique(maintain_order=True)])
    insert("cantons", [
        {"code": row["Canton"], "name": row["Canton name"],
         "general_conditions": row["General conditions"],
         "source_id": id_of_url[row["Source URL"]],
         "second_check": row["Second check"], "status": row["Status"],
         **canton_passages.get(row["Canton"], NO_PASSAGE)}
        for row in cantons.iter_rows(named=True)
    ])

    vaccine_ids = dict(conn.execute("SELECT name, id FROM vaccines"))
    canton_ids = dict(conn.execute("SELECT code, id FROM cantons"))

    conditions = []
    for row in classification.iter_rows(named=True):
        values = {column: row[header] for column, header in CONDITIONS.items()}
        if values["vaccine_exceptions"] == "None":  # the Excel writes the word
            values["vaccine_exceptions"] = None
        conditions.append({"canton_id": canton_ids[row["Canton"]], **values})
    insert("canton_conditions", conditions)

    insert("cantonal_permissions", [
        {
            "canton_id": canton_ids[row["Canton"]],
            "vaccine_id": vaccine_ids[row["Vaccine"]],
            "pharmacy_allowance": row["Pharmacist may vaccinate"],
            "polio_allowance": POLIO_ALLOWANCE.get(row["Canton"], "Allowed")
                               if row["Vaccine"] == DTP_VACCINE else None,
            "prescription_required": PRESCRIPTION[row["Prescription needed"]],
            "minimum_age": None if row["Min. age"] is None else int(row["Min. age"]),
            "note": row["Vaccine-specific note"],
            "status": row["Status"],
            "pharmasuisse_allowance": row["pharmaSuisse 11.11.2026"],
            # The Excel always names the cantonal text, even if only pharmaSuisse says it
            "source_id": "D04" if row["Status"].startswith("Confirmed (pharmaSuisse")
                         else id_of_url[row["Source URL"]],
        }
        for row in df.iter_rows(named=True)
    ])

    # vaccine_id stays NULL for 'All vaccines' and vaccines not in the cantonal table
    insert("coverage_rules", [
        {"id": row["id"], "vaccine_id": vaccine_ids.get(VACCINE_OF_KLV_NAME.get(row["vaccine"])),
         "section": row["section"], "klv_vaccine": row["vaccine"], "rule_type": row["rule_type"],
         "applies_to": row["applies_to"], "rule_or_schedule": row["rule_or_schedule"],
         "source_id": "D02", "page": row["page"], "passage": klv_passages[row["id"]],
         **klv_conditions.get(row["id"], NO_CONDITIONS)}
        for row in klv_rows
    ])
    insert("doctor_order_rules", read_csv(DOCTOR_ORDER_PATH))
    insert("schedule_rules", [
        {"vaccine_id": vaccine_ids[row.pop("vaccine")], **row} for row in read_csv(SCHEDULE_PATH)
    ])
    insert("coadministration_rules", read_csv(COADMINISTRATION_PATH))

    # Vaccine composition. Ingredients: only those at least one product contains
    products, names, ingredients, contents, components = [], [], {}, [], []
    for product in composition["vaccines"]:
        products.append({"id": product["id"], "manufacturer": product["manufacturer"],
                         "disease_fr": product["disease_fr"],
                         "vaccine_type": product["vaccine_type"],
                         "source_id": COMPOSITION_SOURCE, "page": product["source_page"]})
        names += [{"name": name, "product_id": product["id"]} for name in product["product_names"]]
        codes = []
        for kind, items in (("antibiotic", product["antibiotics"]),
                            ("excipient", product["excipients"])):
            for item in items:
                ingredients[item["code"]] = {"code": item["code"], "name_fr": item["name_fr"],
                                             "name_en": INGREDIENT_EN[item["code"]], "kind": kind}
                codes.append(item["code"])
        for column, (code, name_fr, name_en) in ALLERGEN_COLUMNS.items():
            if product[column]:
                ingredients[code] = {"code": code, "name_fr": name_fr, "name_en": name_en,
                                     "kind": "allergen"}
                codes.append(code)
        contents += [{"product_id": product["id"], "ingredient_code": code}
                     for code in dict.fromkeys(codes)]
        components += [{"product_id": product["id"], "component": component}
                       for component in COMPONENTS_OF_DISEASE.get(product["disease_fr"], [])]

    known = {row[0] for row in conn.execute("SELECT DISTINCT component FROM schedule_rules")}
    if {c["component"] for c in components} - known:
        raise ValueError(f"COMPONENTS_OF_DISEASE names unknown components: "
                         f"{ {c['component'] for c in components} - known }")
    insert("products", products)
    insert("product_names", names)
    insert("ingredients", list(ingredients.values()))
    insert("product_ingredients", contents)
    insert("product_components", components)

for table in TABLES:
    count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    print(f"{table}: {count} rows")

conn.close()
