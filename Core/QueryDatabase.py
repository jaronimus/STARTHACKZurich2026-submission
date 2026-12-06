import sqlite3
from contextlib import closing
from pathlib import Path

# Resolved from this file's location, so the script works from any folder
DB_PATH = Path(__file__).resolve().parent.parent / "Databases" / "vaccines.db"


def query(sql, params=()):
    # mode=ro: read-only, and fail if the database is missing
    with closing(sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True)) as conn:  # 1. connect
        conn.row_factory = sqlite3.Row            # access columns by name
        return conn.execute(sql, params).fetchall()  # 2. execute + 3. fetch
                                                  # 4. close (automatic)


# Add one function per question you want to ask. Use ? for values, never f-strings.
def rules_for_canton(code):
    return query(
        """
        SELECT v.name AS vaccine, r.pharmacy_allowance,
               r.prescription_required, r.minimum_age,
               s.title AS source_title, s.version AS source_version, s.url AS source_url
        FROM cantonal_permissions r
        JOIN vaccines v ON v.id = r.vaccine_id
        JOIN cantons  c ON c.id = r.canton_id
        JOIN sources  s ON s.id = r.source_id
        WHERE c.code = ?
        ORDER BY v.name
        """,
        (code,),
    )

def rules_for_vaccine(vaccine):
    return query(
        """
        SELECT c.code AS canton, r.pharmacy_allowance,
               r.prescription_required, r.minimum_age,
               s.title AS source_title, s.version AS source_version, s.url AS source_url
        FROM cantonal_permissions r
        JOIN vaccines v ON v.id = r.vaccine_id
        JOIN cantons  c ON c.id = r.canton_id
        JOIN sources  s ON s.id = r.source_id
        WHERE v.name = ?
        ORDER BY c.code
        """,
        (vaccine,),
    )


def conditions_for_canton(code):
    return query(
        """
        SELECT c.code AS canton, c.general_conditions, cc.*
        FROM canton_conditions cc
        JOIN cantons c ON c.id = cc.canton_id
        WHERE c.code = ?
        """,
        (code,),
    )


# Does insurance pay? Rules for this vaccine and for all vaccines.
def coverage_for_vaccine(vaccine):
    return query(
        """
        SELECT k.id, k.section, k.klv_vaccine AS vaccine, k.rule_type, k.applies_to,
               k.rule_or_schedule, k.min_age, k.max_age, k.risk_group, k.page, k.passage,
               s.title AS source_title, s.version AS source_version, s.url AS source_url
        FROM coverage_rules k
        JOIN sources s ON s.id = k.source_id
        LEFT JOIN vaccines v ON v.id = k.vaccine_id
        WHERE k.klv_vaccine = 'All vaccines' OR v.name = ?
        ORDER BY k.id
        """,
        (vaccine,),
    )


# Is the person due? How to read the rules: see schedule_rules in CreateEmptyDatabase.py
def schedule_for_vaccine(vaccine):
    return query(
        """
        SELECT r.*, s.title AS source_title, s.version AS source_version, s.url AS source_url
        FROM schedule_rules r
        JOIN vaccines v ON v.id = r.vaccine_id
        JOIN sources  s ON s.id = r.source_id
        WHERE v.name = ?
        ORDER BY r.component, r.priority
        """,
        (vaccine,),
    )


# When is a doctor's order needed, in every canton?
def doctor_order_rules():
    return query(
        """
        SELECT d.*, s.title AS source_title, s.version AS source_version, s.url AS source_url
        FROM doctor_order_rules d
        JOIN sources s ON s.id = d.source_id
        ORDER BY d.id
        """
    )


# May several vaccines be given at the same visit? Rules with their source
def coadministration_rules():
    return query(
        """
        SELECT r.*, s.title AS source_title, s.version AS source_version, s.url AS source_url
        FROM coadministration_rules r
        JOIN sources s ON s.id = r.source_id
        ORDER BY r.id
        """
    )


# Every ingredient a product can contain, e.g. to pick a person's allergies
def ingredients():
    return query("SELECT * FROM ingredients ORDER BY kind, name_en")


# Products that can be given for this schedule_rules.component, with what is in them.
#   [{"id": 9, "names": ["Encepur N", ...], "vaccine_type": "inactivated",
#     "ingredients": [{"code": "N", "name_en": "neomycin", ...}, ...], "source_title": ...}]
def products_for_component(component):
    rows = query(
        """
        SELECT p.id, p.manufacturer, p.disease_fr, p.vaccine_type, p.page,
               s.title AS source_title, s.version AS source_version, s.url AS source_url
        FROM products p
        JOIN product_components pc ON pc.product_id = p.id
        JOIN sources s ON s.id = p.source_id
        WHERE pc.component = ?
        ORDER BY p.id
        """,
        (component,),
    )
    products = []
    for row in rows:
        product = dict(row)
        product["names"] = [r["name"] for r in query(
            "SELECT name FROM product_names WHERE product_id = ? ORDER BY name", (row["id"],))]
        product["ingredients"] = [dict(r) for r in query(
            """
            SELECT i.* FROM product_ingredients pi
            JOIN ingredients i ON i.code = pi.ingredient_code
            WHERE pi.product_id = ?
            ORDER BY i.kind, i.name_en
            """,
            (row["id"],),
        )]
        products.append(product)
    return products


# Everything known about one vaccine in one canton.
# Prefixes: rule_ = this canton + vaccine, canton_ = the canton's general text,
# classification_ = the breakdown of that text into criteria.
# klv_rules, schedule_rules and doctor_order_rules are lists, see the functions above.
def vaccine_in_canton(code, vaccine):
    rows = query(
        """
        SELECT c.code AS canton, c.name AS canton_name, v.name AS vaccine,

               r.pharmacy_allowance, r.polio_allowance, r.prescription_required, r.minimum_age,
               r.note              AS rule_note,
               r.status            AS rule_status,
               r.pharmasuisse_allowance,
               rs.title            AS rule_source_title,
               rs.url              AS rule_source_url,
               rs.version          AS rule_source_date,

               c.general_conditions,
               cs.title            AS canton_source_title,
               cs.url              AS canton_source_url,
               cs.version          AS canton_source_date,
               c.second_check      AS canton_second_check,
               c.status            AS canton_status,
               c.passage           AS canton_passage,
               c.passage_language  AS canton_passage_language,
               c.passage_page      AS canton_passage_page,
               c.passage_version   AS canton_passage_version,
               c.passage_url       AS canton_passage_url,

               cc.profile, cc.general_min_age, cc.age_wording,
               cc.healthy_requirement, cc.no_particular_risk, cc.pregnancy,
               cc.contraindication, cc.immunodeficiency, cc.autoimmune_disease,
               cc.live_vaccines, cc.off_label_use, cc.vaccine_list_basis,
               cc.first_followup_doses, cc.combination_vaccines,
               cc.special_permit, cc.payment_prescription,
               cc.vaccine_exceptions,
               cc.source_reliability AS classification_source_reliability,
               cc.source_date        AS classification_source_date
        FROM cantonal_permissions r
        JOIN vaccines v  ON v.id = r.vaccine_id
        JOIN cantons  c  ON c.id = r.canton_id
        JOIN sources  rs ON rs.id = r.source_id
        JOIN sources  cs ON cs.id = c.source_id
        -- LEFT JOIN: a missing classification must not hide the rule
        LEFT JOIN canton_conditions cc ON cc.canton_id = c.id
        WHERE c.code = ? AND v.name = ?
        """,
        (code, vaccine),
    )
    if not rows:
        return None   # unknown canton or vaccine
    info = dict(rows[0])
    info["klv_rules"] = [dict(row) for row in coverage_for_vaccine(vaccine)]
    info["schedule_rules"] = [dict(row) for row in schedule_for_vaccine(vaccine)]
    info["doctor_order_rules"] = [dict(row) for row in doctor_order_rules()]
    return info


if __name__ == "__main__":
    code, vaccine = "AG", "COVID-19"
    print(f"{vaccine} in canton {code}:")
    info = vaccine_in_canton(code, vaccine)
    for key, value in (info or {}).items():
        print(f"  {key}: {value}")
