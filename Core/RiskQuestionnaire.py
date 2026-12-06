"""Health questionnaire on chronic diseases and special risk groups, and the vaccinations the
Swiss recommendations list for them (Table 5, Data/vaccinationrecommendation.md).

Rule based and deterministic: every category, condition, vaccination and restriction is read from
the Markdown file. This module adds only plain-language English labels (the page translates them
with UI/translations.csv) and what each vaccination protects against. It decides nothing: the
result is preliminary and a pharmacist confirms it.

Answers (recommend()):
    {"general": "yes" | "no" | "unsure",              # any chronic disease or medical risk factor?
     "categories": {"1": {"answer": "yes" | "no" | "unsure", "items": ["1.1", ...], "other": bool}},
     "other_conditions": "free text"}                   # anything not listed, for the pharmacist
"""
import re
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "Data" / "vaccinationrecommendation.md"

# Categories asked separately, after the chronic diseases (by their heading in the Markdown file)
SPECIAL = ("Schwangerschaft", "Frühgeborene", "Neugeborene")
# Items offered as one choice: a pregnant woman belongs to both
TOGETHER = {"Schwangerschaft": [("Direkter Schutz der Schwangeren", "Passive Immunisierung von Neugeborenen")]}
ANSWERS = ("yes", "no", "unsure")

# Markdown text (German) -> plain-language English. The page translates the English (translations.csv)
EN = {
    # Categories
    "Kardio-vaskuläre Erkrankungen": "Heart and blood vessels",
    "Lungenerkrankungen": "Lungs",
    "Lebererkrankungen": "Liver",
    "Milz": "Spleen",
    "Nierenerkrankungen": "Kidneys",
    "Neuromuskuläre Erkrankungen": "Nerves and muscles",
    "Stoffwechselerkrankungen": "Metabolism",
    "Neoplasien": "Cancer",
    "Transplantationen": "Transplants",
    "Medikamentöse Immunsuppression": "Medicines or treatment that weaken the immune system",
    "HIV": "HIV",
    "Angeborene Immunschwäche": "Immune weakness from birth",
    "HNO": "Ear, nose and throat",
    "Kopf": "Head",
    "Chromosomenanomalie": "Chromosomes",
    "Schwangerschaft": "Pregnancy",
    "Frühgeborene": "Babies born too early",
    "Neugeborene": "Newborn babies",
    # Conditions
    "Herzinsuffizienz": "Heart failure (weak heart)",
    "Herzerkrankung / angeborene Fehlbildung": "Heart disease, or a heart defect from birth",
    "Schlaganfall / symptomatische Vaskulopathie": "Stroke, or a disease of the blood vessels that causes symptoms",
    "Arterielle Hypertonie mit Endorganschaden": "High blood pressure that has already damaged organs",
    "Therapie-resistente arterielle Hypertonie": "High blood pressure that stays high despite treatment",
    "Pulmonalarterielle Hypertonie": "High blood pressure in the lungs (pulmonary arterial hypertension)",
    "Chronisch obstruktive Pneumopathie (COPD)": "COPD (chronic obstructive lung disease)",
    "Schweres Asthma": "Severe asthma",
    "Bronchiektasen durch Antikörpermangel": "Widened airways (bronchiectasis) due to a lack of antibodies",
    "Andere Lungenerkrankungen": "Other lung disease",
    "Lungenfibrose": "Scarring of the lungs (pulmonary fibrosis)",
    "Lungenemphysem": "Emphysema",
    "Asthma bronchiale": "Asthma",
    "Chronische Lebererkrankung": "Long-term (chronic) liver disease",
    "Leberzirrhose": "Cirrhosis of the liver",
    "Anatomische oder funktionelle Asplenie": "No spleen, or a spleen that does not work",
    "Niereninsuffizienz": "Kidneys that do not work well (kidney failure)",
    "Nephrotisches Syndrom": "Nephrotic syndrome (the kidneys lose protein)",
    "Neuromuskuläre Erkrankung": "Disease of the nerves and muscles",
    "Diabetes": "Diabetes",
    "Adipositas": "Severe overweight (obesity)",
    "Zöliakie": "Coeliac disease",
    "Lymphom / Leukämie / Myelom": "Lymphoma, leukaemia or myeloma",
    "Solider maligner Tumor unter aktiver zytotoxischer Chemotherapie":
        "Cancer (solid tumour) treated with chemotherapy now",
    "Kandidaten für eine Solidorgantransplantation": "Waiting for an organ transplant",
    "Empfänger einer Solidorgantransplantation": "Has received an organ transplant",
    "Empfänger einer Blut-Stammzelltransplantation": "Has received a blood stem cell transplant",
    "Autoimmunkrankheit, welche eine Immunsuppression erfordert":
        "Autoimmune disease that needs treatment weakening the immune system",
    "Systemische Langzeitkortikoidtherapie": "Long-term cortisone treatment (tablets or injections)",
    "Radiotherapie": "Radiotherapy",
    "HIV-Infektion mit CD4+-Zellen ≥ 15 %": "HIV, CD4 cells 15 % or more",
    "HIV-Infektion mit CD4+-Zellen < 15 %": "HIV, CD4 cells below 15 %",
    "Angeborene Immundefizienz / Variables Immundefektsyndrom":
        "Immune deficiency from birth, or common variable immune deficiency (CVID)",
    "Mangel im klassischen oder alternativen Weg der Komplementaktivierung":
        "Complement deficiency (classical or alternative pathway of the immune system)",
    "Mangel an Mannose-bindendem Lektin / Defizitäre Antwort auf Polysaccharide":
        "Mannose-binding lectin deficiency, or a weak immune response to polysaccharides",
    "Cochleaimplantat": "Cochlear implant (hearing implant)",
    "Schädelbasisfraktur / Schädelfehlbildung": "Fracture of the skull base, or a malformed skull",
    "Zerebrospinale Liquorfistel": "Leak of brain fluid (cerebrospinal fluid leak)",
    "Trisomie 21": "Down syndrome (trisomy 21)",
    "Direkter Schutz der Schwangeren": "Pregnant: protection for the mother",
    "Passive Immunisierung von Neugeborenen": "Pregnant: protection for the newborn baby",
    "Post-partum-Periode": "Recently gave birth (time after the birth)",
    "Frühgeburt": "Born too early (premature birth)",
    "Mutter HBsAg-positiv": "The mother has hepatitis B (HBsAg positive)",
    # Restrictions
    "Krankheitsstadium beachten.": "Depends on the stage of the disease.",
    "Verlängerte oder häufige Behandlung mit oralen Steroiden.":
        "Applies with long or frequent treatment with cortisone tablets (oral steroids).",
    "Auswirkungen auf Herz-, Lungen- oder Nierenfunktion.": "Applies if the heart, lungs or kidneys are affected.",
    "Auswirkungen auf die Funktion von Herz, Lungen oder Nieren.":
        "Applies if the heart, lungs or kidneys are affected.",
    "BMI beachten.": "Depends on the body mass index (BMI).",
    "Neudiagnose bei Erwachsenen.": "Applies to adults with a new diagnosis.",
    "Hepatitis A 12 Monate nach Lebertransplantation.": "Hepatitis A: 12 months after a liver transplant.",
    "Bei Erwachsenen: ≥ 200 Zellen/µl": "In adults: 200 or more CD4 cells per µl.",
    "Bei Erwachsenen: < 200 Zellen/µl": "In adults: fewer than 200 CD4 cells per µl.",
    "In situ oder geplant.": "The implant is in place or planned.",
    "Schwangerschaftswoche beachten.": "Depends on the week of pregnancy.",
    "Falls nicht während der Schwangerschaft geimpft.": "If not vaccinated during the pregnancy.",
    "Geburt vor der 32+0 Schwangerschaftswoche ODER Geburtsgewicht < 1500 g":
        "Born before week 32+0 of pregnancy, or birth weight under 1500 g.",
    "Zusätzliche Bedingungen beachten.": "Further conditions apply: the pharmacist checks them.",
    "Direkter Schutz der Schwangeren.": "Protects the pregnant woman herself.",
    "Passiver Schutz des Neugeborenen.": "The mother's antibodies protect the newborn baby.",
    "Tabelle 5, Schweizer Impfempfehlungen, Februar 2026.":
        "Table 5, Swiss vaccination recommendations, February 2026",
    # Vaccinations
    "Influenza": "Influenza",
    "Covid-19": "COVID-19",
    "Pneumokokken": "Pneumococcal",
    "Herpes Zoster": "Herpes zoster (shingles)",
    "Hepatitis A": "Hepatitis A",
    "Hepatitis B": "Hepatitis B",
    "Meningokokken A, C, W, Y und B": "Meningococcal (A, C, W, Y and B)",
    "RSV": "RSV",
    "Pertussis": "Pertussis",
}

# What each vaccination protects against (general information, not a criterion)
PROTECTS = {
    "Influenza": "The flu (influenza), a virus infection of the airways.",
    "Covid-19": "COVID-19, an infection with the coronavirus.",
    "Pneumokokken": "Pneumococcal bacteria, which can cause pneumonia, meningitis and blood poisoning.",
    "Herpes Zoster": "Shingles, a painful rash, and the nerve pain that can follow it.",
    "Hepatitis A": "Hepatitis A, a virus infection of the liver.",
    "Hepatitis B": "Hepatitis B, a virus infection of the liver.",
    "Meningokokken A, C, W, Y und B": "Meningococcal bacteria, which can cause meningitis and blood poisoning.",
    "RSV": "RSV, a virus that infects the airways and can be serious in babies.",
    "Pertussis": "Whooping cough (pertussis), which is dangerous for babies.",
}


def en(text):
    return EN.get(text, text)


def _rules():
    return {"vaccines": [], "conditions": [], "footnotes": {}, "examples": [], "includes": [], "effect": None}


# "Covid-19*" -> ("Covid-19", True, None), "Hepatitis A (1)" -> ("Hepatitis A", False, "(1)")
def _vaccine(text):
    marker = re.search(r"\s*(\(\d+\))$", text)
    if marker:
        text = text[:marker.start()]
    star = text.endswith("*")
    return {"name": text.rstrip("*").strip(), "star": star, "footnote": marker[1] if marker else None}


def parse(text):
    """The Markdown file as {"categories": [...], "legend": {...}, "date": ...}.

    Headings directly after each other share the recommendations below them. A heading that ends
    with '/' or a lower-case word continues on the next heading line (German nouns are capitalised)."""
    categories, legend, date = [], {}, None
    category = heads = rules = None
    joins = False        # the last heading continues on the next line
    field = None         # list the indented lines below a "- Key:" line go to
    last = None          # (dict, key) of the text a wrapped line continues
    in_legend = False
    for raw in text.splitlines():
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped:
            continue
        if line.startswith("Stand:"):
            date = line.split(":", 1)[1].strip()
            continue
        if line.startswith("## "):
            found = re.match(r"## (\d+)\.\s+(.+)", line)
            in_legend = not found and "Legende" in line
            category = {"id": found[1], "name": found[2].strip(), "items": []} if found else None
            if category:
                categories.append(category)
            heads, rules, joins, field, last = [], None, False, None, None
            continue
        if in_legend:
            item = re.match(r"- (\S+?):\s*(.*)", line)
            if item:
                legend[item[1]] = item[2]
                last = (legend, item[1])
            elif last:
                last[0][last[1]] = f"{last[0][last[1]]} {stripped}".strip()
            continue
        if category is None:
            continue
        if line.startswith("### "):
            title = line[4:].strip()
            if rules is not None:                 # a new group of headings starts
                heads, rules = [], None
            if heads and joins:
                heads[-1] = f"{heads[-1]} {title}"
            else:
                heads.append(title)
            words = title.split()
            joins = title.endswith("/") or words[-1][:1].islower()
            continue
        if rules is None:                         # first line below the headings: the items
            rules = _rules()
            for title in heads:
                category["items"].append({"id": f"{category['id']}.{len(category['items']) + 1}",
                                          "name": title, "rules": rules})
        top = re.match(r"- ([^:]+):\s*(.*)", line)
        if top and not line.startswith(" "):
            key, value = top[1].strip(), top[2].strip()
            field, last = None, None
            if key.startswith("Empfohlene Impfungen"):
                field = rules["vaccines"]
            elif key == "Bedingung" or key.startswith("Bedingung bei"):
                who = key[len("Bedingung "):]       # "bei Erwachsenen"
                prefix = f"{who[:1].upper()}{who[1:]}: " if who else ""
                rules["conditions"].append(prefix + value)
                field = last = (rules["conditions"], len(rules["conditions"]) - 1)
            elif key.startswith("Bedingung ("):
                marker = key[len("Bedingung "):]
                rules["footnotes"][marker] = value
                last = (rules["footnotes"], marker)
            elif key == "Wirkung":
                rules["effect"] = value
                last = (rules, "effect")
            elif key == "Beispiele":
                field = rules["examples"]
            elif key == "Einschliesslich":
                field = rules["includes"]
            continue
        sub = re.match(r"\s+- (.+)", line)
        if sub and isinstance(field, list):
            field.append(_vaccine(sub[1].strip()) if field is rules["vaccines"] else sub[1].strip())
        elif last is not None:                    # wrapped text, or a sub-list of a condition
            container, key = last
            container[key] = f"{container[key]} {sub[1].strip() if sub else stripped}".strip()
    return {"categories": categories, "legend": legend, "date": date}


def load(path=SOURCE):
    return parse(Path(path).read_text(encoding="utf-8"))


def questionnaire(data=None):
    """The questions for the page, in the order of the Markdown file: chronic diseases first,
    then the special groups. Texts in plain English"""
    data = data or load()
    out = {"chronic": [], "special": [], "source": en(data["legend"].get("Quelle", "")), "date": data["date"]}
    for category in data["categories"]:
        merged = TOGETHER.get(category["name"], [])
        by_name = {item["name"]: item for item in category["items"]}
        options, done = [], set()
        for item in category["items"]:
            if item["name"] in done:
                continue
            group = next((names for names in merged if item["name"] in names), (item["name"],))
            done.update(group)
            rules = item["rules"]
            options.append({
                "items": [by_name[name]["id"] for name in group],
                "label": en(item["name"]) if len(group) == 1 else
                         {"Schwangerschaft": "Pregnant now"}.get(category["name"], " + ".join(en(n) for n in group)),
                "examples": [en(text) for text in rules["examples"]],
                "includes": [en(text) for text in rules["includes"]],
                # Shown with the choice when it says who belongs to it (e.g. birth before week 32+0)
                "conditions": [en(text) for text in rules["conditions"]] if len(group) == 1 else [],
            })
        out["special" if category["name"] in SPECIAL else "chronic"].append(
            {"id": category["id"], "label": en(category["name"]), "options": options})
    return out


def recommend(answers, data=None):
    """Possible vaccinations for the answers, one entry per vaccination with every reason, and the
    answers the pharmacist must look at. Raises ValueError for answers that do not fit"""
    data = data or load()
    if not isinstance(answers, dict) or not isinstance(answers.get("categories", {}), dict):
        raise ValueError("The answers are not in the expected form")
    general = answers.get("general")
    if general not in ANSWERS:
        raise ValueError("Answer whether there is a chronic disease or medical risk factor")
    given = answers.get("categories") or {}
    star = data["legend"].get("*", "")
    recommendations, review = {}, []
    if general == "unsure":
        review.append({"kind": "general_unsure"})
    for category in data["categories"]:
        special = category["name"] in SPECIAL
        answer = given.get(category["id"]) or {}
        if not isinstance(answer, dict) or not isinstance(answer.get("items") or [], list):
            raise ValueError("The answers are not in the expected form")
        if not special and general == "no":
            continue
        choice = answer.get("answer")
        if choice not in ANSWERS:
            review.append({"kind": "not_answered", "category": en(category["name"])})
            continue
        if choice == "unsure":
            review.append({"kind": "category_unsure", "category": en(category["name"])})
            continue
        if choice == "no":
            continue
        items = {item["id"]: item for item in category["items"]}
        chosen = answer.get("items") or []
        if len(items) == 1 and not chosen and not answer.get("other"):
            chosen = list(items)                  # the category is its only condition
        unknown = [item for item in chosen if item not in items]
        if unknown:
            raise ValueError(f"Unknown condition: {', '.join(map(str, unknown))}")
        if answer.get("other"):
            review.append({"kind": "other_in_category", "category": en(category["name"])})
        if not chosen and not answer.get("other"):
            review.append({"kind": "no_condition_chosen", "category": en(category["name"])})
        for item_id in [i for i in items if i in chosen]:   # order of the Markdown file
            item, rules = items[item_id], items[item_id]["rules"]
            for vaccine in rules["vaccines"]:
                entry = recommendations.setdefault(vaccine["name"], {
                    "vaccine": en(vaccine["name"]), "protects": PROTECTS.get(vaccine["name"], ""),
                    "reasons": [], "conditions": []})
                reason = {"category": en(category["name"]), "condition": en(item["name"]),
                          "effect": en(rules["effect"]) if rules["effect"] else None}
                if reason not in entry["reasons"]:
                    entry["reasons"].append(reason)
                notes = list(rules["conditions"])
                if vaccine["footnote"] and vaccine["footnote"] in rules["footnotes"]:
                    notes.append(rules["footnotes"][vaccine["footnote"]])
                if vaccine["star"] and star:
                    notes.append(star)
                for note in notes:
                    restriction = {"condition": en(item["name"]), "text": en(note)}
                    if restriction not in entry["conditions"]:
                        entry["conditions"].append(restriction)
    other = str(answers.get("other_conditions") or "").strip()
    if other:
        review.append({"kind": "other_conditions", "text": other[:500]})
    return {"recommendations": list(recommendations.values()), "review": review, "preliminary": True,
            "source": en(data["legend"].get("Quelle", "")), "date": data["date"]}
