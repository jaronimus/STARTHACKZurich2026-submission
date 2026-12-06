from calendar import monthrange
from datetime import date, timedelta

import QueryDatabase

INDICATIONS = ("All persons / age-based", "Increased risk", "Post-exposure")
LIMITS = ("Note", "Specific limitation")


# Does insurance pay? (KLV, same in every canton)
# risk_groups: groups the person belongs to, e.g. ["Chronic condition (COVID-19 list)"]
# Earlier doses are not checked here, see schedule_rules
def check_coverage(canton, vaccine, age, risk_groups=()):
    info = QueryDatabase.vaccine_in_canton(canton, vaccine)
    if info is None:
        return None   # unknown canton or vaccine

    matching = []   # age and risk group fit
    to_ask = {}     # age fits, but only for this risk group -> its rules
    limits = []     # must be respected as well
    for rule in info["klv_rules"]:
        if rule["rule_type"] in LIMITS:
            limits.append(rule)
        if rule["rule_type"] not in INDICATIONS:
            continue
        if rule["min_age"] is not None and age < rule["min_age"]:
            continue
        if rule["max_age"] is not None and age > rule["max_age"]:
            continue
        if rule["risk_group"] is None or rule["risk_group"] in risk_groups:
            matching.append(rule)
        else:
            to_ask.setdefault(rule["risk_group"], []).append(rule)

    return {"matching": matching, "to_ask": to_ask, "limits": limits}


# Print the answer of check_coverage
def print_coverage(coverage):
    print("\nInsurance can pay, if the dose is due:")
    for rule in coverage["matching"]:
        print(f"- [{rule['vaccine']}] {rule['applies_to']} -> {rule['rule_or_schedule']}")
    if not coverage["matching"]:
        print("- no rule fits so far")

    print("\nAsk if the person belongs to one of these groups:")
    for group, rules in coverage["to_ask"].items():
        print(f"- {group}")
        for rule in rules:
            print(f"    [{rule['vaccine']}] {rule['applies_to']} -> {rule['rule_or_schedule']}")
    if not coverage["to_ask"]:
        print("- nothing to ask")

    print("\nLimits to check:")
    for rule in coverage["limits"]:
        print(f"- [{rule['vaccine']}] {rule['applies_to']}: {rule['rule_or_schedule']}")


# schedule_rules.component -> coverage_rules.klv_vaccine
KLV_NAMES = {
    "Influenza": "Influenza",
    "COVID-19": "COVID-19",
    "TBE (FSME)": "Tick-borne encephalitis (FSME)",
    "Herpes zoster (shingles)": "Herpes zoster",
    "Pneumococcal": "Pneumococci",
    "Diphtheria-tetanus": "Diphtheria and tetanus",
    "Pertussis": "Pertussis",
    "Poliomyelitis": "Poliomyelitis",
    "Meningococci A, C, W, Y": "Meningococci A, C, W, Y",
    "Meningococci B": "Meningococci B",
    "RSV": "RSV",
}
POLIO = "Poliomyelitis"


# COVERED, NOT_COVERED or UNKNOWN (an open group could still make it covered)
def insurance_status(coverage, component, groups):
    name = KLV_NAMES.get(component)
    if name is None:
        return "UNKNOWN"
    if any(rule["vaccine"] == name for rule in coverage["matching"]):
        return "COVERED"
    for group, rules in coverage["to_ask"].items():
        if belongs(group, groups) is None and any(rule["vaccine"] == name for rule in rules):
            return "UNKNOWN"
    return "NOT_COVERED"


# When does insurance pay, by the age limits of the KLV rules the person fits?
# Returns (from, until):
#   from:  first day insurance pays, if no rule fits today but one will at a later age
#          (e.g. the 65th birthday for influenza). None if it pays now, or never by age alone
#   until: last day insurance pays, if it pays now and every fitting rule ends at an age
#          (e.g. pertussis catch-up up to 25: the day before the 26th birthday). None if no end
# Only rules for groups the person belongs to count: an open question gives no date
def insurance_dates(klv_rules, component, groups, birth_date, today):
    name = KLV_NAMES.get(component)
    if name is None:
        return None, None
    age = age_on(birth_date, today)
    rules = [r for r in klv_rules if r["vaccine"] == name and r["rule_type"] in INDICATIONS
             and belongs(r["risk_group"], groups) is True]
    now = [r for r in rules if (r["min_age"] is None or age >= r["min_age"])
           and (r["max_age"] is None or age <= r["max_age"])]
    if now:
        if any(r["max_age"] is None for r in now):
            return None, None
        return None, max(birthday(birth_date, r["max_age"] + 1) for r in now) - timedelta(days=1)
    later = [birthday(birth_date, r["min_age"]) for r in rules
             if r["min_age"] is not None and age < r["min_age"]]
    return (min(later) if later else None), None


# ---------------------------------------------------------------------------
# Step 1: facts about the person
#   groups: {"Pregnant": False, ...}    a missing group = not asked yet
#   doses:  {"TBE (FSME)": [(date, product), ...], ...}    keys = schedule_rules.component
#           [] = documented: none, None = no documentation, missing = not asked yet
#           An unreadable date or product is None
# ---------------------------------------------------------------------------

# Narrow group -> wider group that always includes it
PART_OF = {
    "Pregnant, weeks 32+0 to 36+0, due October-March": "Pregnant, 2nd or 3rd trimester",
    "Pregnant, 2nd or 3rd trimester": "Pregnant",
    "Pregnant": "Pregnant or gave birth in the last 4 weeks",
    "Severe immunodeficiency": "Immunodeficiency",
    "HIV with CD4 below 15% or 200/µl": "Immunodeficiency",
    "After stem cell transplant": "Transplant (waiting list or received)",
}
TBE_AREA = "Lives or stays in a TBE risk area"
PREGNANCY_MAX_AGE = 60   # older persons are not asked. Our assumption, not from a source

# Products that change the schedule. Any other name is asked again
PRODUCTS = {
    "Herpes zoster (shingles)": ("Adjuvanted subunit vaccine", "Live zoster vaccine"),
    "Pneumococcal": ("PCV13", "PCV15", "PCV20", "PCV21", "PPV23"),
}
NOT_COUNTED = ("Live zoster vaccine", "PPV23")   # do not count as a dose of today's vaccine

# Questions that are not a group
ASK_HISTORY = "Earlier doses"
ASK_DATE = "Date of every earlier dose"
ASK_PRODUCT = "Product of every earlier dose"


def with_wider(group):
    chain = [group]
    while chain[-1] in PART_OF:
        chain.append(PART_OF[chain[-1]])
    return chain


# All groups the person is in, including the wider ones
def yes_groups(groups):
    return {wider for group, answer in groups.items() if answer for wider in with_wider(group)}


# True, False or None (must be asked)
def belongs(group, groups):
    if group is None or group in yes_groups(groups):
        return True
    if any(groups.get(wider) is False for wider in with_wider(group)):
        return False
    return None


def add_months(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def birthday(birth_date, age):
    return add_months(birth_date, 12 * age)


def age_on(birth_date, day):
    age = day.year - birth_date.year
    return age if birthday(birth_date, age) <= day else age - 1


# ---------------------------------------------------------------------------
# Step 2: is the person due, and when?
# ---------------------------------------------------------------------------

# Doses that count for this rule, and the dose the interval starts from
def relevant_doses(rule, doses, birth_date):
    counted = [dose for dose in doses if dose[1] not in NOT_COUNTED]
    if (rule["note"] or "").startswith("Count only doses from age 11"):
        counted = [dose for dose in counted if age_on(birth_date, dose[0]) >= 11]
    last = (counted or doses)[-1] if doses else None
    return counted, last


# Do age and earlier doses fit? (the risk group is checked in next_dose)
def fits(rule, doses, birth_date, when):
    counted, last = relevant_doses(rule, doses, birth_date)
    values = {
        ("min_age", "max_age"): age_on(birth_date, when),
        ("min_doses", "max_doses"): len(counted),
        ("first_dose_min_age", "first_dose_max_age"):
            age_on(birth_date, (counted or doses)[0][0]) if doses else None,
        ("last_dose_min_age", "last_dose_max_age"):
            age_on(birth_date, last[0]) if last else None,
    }
    for (low, high), value in values.items():
        # Never vaccinated: 'last dose at 24 or younger' is still true (plan p. 14)
        if rule[low] is not None and (value is None or value < rule[low]):
            return False
        if rule[high] is not None and value is not None and value > rule[high]:
            return False
    if rule["min_later_doses"] is not None:
        later = [dose for dose in counted if age_on(birth_date, dose[0]) >= rule["later_doses_from_age"]]
        if len(later) < rule["min_later_doses"]:
            return False
    if rule["previous_product"]:
        return bool(last and last[1] and last[1] in rule["previous_product"])
    return True


# 15 October of the current autumn/winter (September-February), or of the next one
def season_start(day):
    return date(day.year - 1 if day.month <= 2 else day.year, 10, 15)


# Why a rule fits, for 'Show calculation'. Each part is [English template, values...],
# so the UI can translate it
def rule_conditions(rule):
    parts = []
    if rule["max_age"] is None:
        parts.append(["Age {} or older", rule["min_age"]])
    else:
        parts.append(["Age {} to {}", rule["min_age"], rule["max_age"]])
    if rule["risk_group"]:
        parts.append(["Group: {}", rule["risk_group"]])
    low, high = rule["min_doses"], rule["max_doses"]
    if high == 0:
        parts.append(["No earlier dose"])
    elif low is not None and high is not None:
        parts.append(["{} to {} earlier doses", low, high])
    elif low is not None:
        parts.append(["{} or more earlier doses", low])
    elif high is not None:
        parts.append(["At most {} earlier doses", high])
    for column, text in (("first_dose_min_age", "First dose at age {} or older"),
                         ("first_dose_max_age", "First dose at age {} or younger"),
                         ("last_dose_min_age", "Last dose at age {} or older"),
                         ("last_dose_max_age", "Last dose at age {} or younger")):
        if rule[column] is not None:
            parts.append([text, rule[column]])
    if rule["min_later_doses"] is not None:
        parts.append(["At least {} of them from age {}", rule["min_later_doses"], rule["later_doses_from_age"]])
    if rule["previous_product"]:
        parts.append(["Last dose was {}", rule["previous_product"]])
    return parts


# Due date and the steps for 'Show calculation'
def due_date(rule, doses, birth_date, when, today):
    steps = [("Rule", rule["id"]), ("Rule applies to", rule_conditions(rule))]
    if rule["action"] in ("Complete", "Optional", "Doctor decides"):
        return None, steps
    last = relevant_doses(rule, doses, birth_date)[1]
    due = when
    if last:
        steps.append(("Last dose", last[0]))
    if last and rule["interval_months"]:
        due = add_months(last[0], rule["interval_months"])
        steps += [("Plus months", rule["interval_months"]), ("Last dose + interval", due)]
    elif not rule["annual"]:
        steps.append(("No dose counted yet, so due from" if not last
                      else "The rule sets no interval, so due from", when))
    if rule["annual"]:
        season = season_start(when)
        label = "Season starts (15 October)"
        # A dose from September to February already covers that season
        if last and (last[0].month >= 9 or last[0].month <= 2):
            covered = add_months(season_start(last[0]), 12)
            if covered > season:
                season, label = covered, "Last dose covers its season. Next season starts"
        due = max(due, season) if last and rule["interval_months"] else season
        steps.append((label, season))
    earliest, why = birthday(birth_date, rule["min_age"]), ("Minimum age", [["{} years", rule["min_age"]]])
    if when > today and when > earliest:   # too old for the first rule by then
        earliest, why = when, ("Checked again from age", [["{} years", age_on(birth_date, when)]])
    if due < earliest:
        due = earliest
        steps += [why, ("Not before", earliest)]
    return due, steps + [("Next dose", due)]


# First rule that fits. Unknown groups count as 'no' here and are returned
def next_dose(rules, doses, birth_date, groups, today):
    when, unknown = today, []
    while True:
        rule = None
        for candidate in rules:
            if not fits(candidate, doses, birth_date, when):
                continue
            answer = belongs(candidate["risk_group"], groups)
            if answer:
                rule = candidate
                break
            if answer is None and candidate["risk_group"] not in unknown:
                unknown.append(candidate["risk_group"])
        if rule is None:
            return None, None, [], unknown
        due, steps = due_date(rule, doses, birth_date, when, today)
        if due is None or rule["max_age"] is None or age_on(birth_date, due) <= rule["max_age"]:
            return rule, due, steps, unknown
        when = birthday(birth_date, rule["max_age"] + 1)   # too old by then: check again


def get_status(rule, due, doses, today):
    if rule is None or rule["action"] in ("Complete", "Optional"):
        return "UP_TO_DATE"
    if rule["action"] == "Doctor decides":
        return "INFO_MISSING"
    if due > today:
        return "UP_TO_DATE"
    if rule["action"] == "Booster" or (rule["annual"] and doses):
        return "BOOSTER_DUE"
    return "CATCH_UP_NEEDED"


def check_schedule(component, rules, birth_date, groups, doses, today):
    def result(status, reason, rule=None, due=None, steps=(), questions=()):
        return {"status": status, "reason": reason, "rule": rule, "next_dose_date": due,
                "calculation": list(steps), "questions": list(questions)}

    age = age_on(birth_date, today)
    if age < 16:
        return result("INFO_MISSING", "The rules only cover persons from 16 years")

    # Rules this person could fall under, whatever the earlier doses are
    possible = [rule for rule in rules if rule["action"] != "Complete"
                and rule["min_age"] <= age and (rule["max_age"] is None or age <= rule["max_age"])
                and belongs(rule["risk_group"], groups) is not False]
    if not possible:
        return result("UP_TO_DATE", "No recommendation for this person")

    if component not in doses:
        return result("INFO_MISSING", "Information missing", questions=[ASK_HISTORY])
    if doses[component] is None:
        return result("INFO_MISSING", "Unknown vaccination status")
    given = doses[component]
    if any(day is None or not birth_date <= day <= today for day, _ in given):
        return result("INFO_MISSING", "Information missing", questions=[ASK_DATE])
    if component in PRODUCTS and any(name not in PRODUCTS[component] for _, name in given):
        return result("INFO_MISSING", "Information missing", questions=[ASK_PRODUCT])
    given = sorted(given, key=lambda dose: dose[0])

    rule, due, steps, unknown = next_dose(rules, given, birth_date, groups, today)
    status = get_status(rule, due, given, today)

    # Only ask for a group if a 'yes' would change the answer
    while unknown:
        other = next_dose(rules, given, birth_date, {**groups, unknown[-1]: True}, today)
        if (get_status(other[0], other[1], given, today), other[1]) != (status, due):
            return result("INFO_MISSING", "Information missing", questions=unknown)
        unknown.pop()

    if rule is None:
        # e.g. PCV20 before 65: the plan does not say what to do from 65
        if given and any(r["previous_product"] for r in possible):
            return result("INFO_MISSING", "The sources do not cover these earlier doses")
        return result("UP_TO_DATE", "No recommendation for this person")
    reason = {"Complete": "Vaccination complete", "Optional": "Optional, not recommended in general",
              "Doctor decides": "A doctor decides on the schedule"}.get(rule["action"])
    return result(status, reason or ("Not due yet" if due > today else "Due now"), rule, due, steps)


# ---------------------------------------------------------------------------
# Step 3: may this pharmacy give it, or is a doctor needed?
# ---------------------------------------------------------------------------

# doctor_order_rules.trigger_condition -> group
DOCTOR_GROUPS = {"Immunodeficiency": "Immunodeficiency", "Pregnancy": "Pregnant"}
# canton_conditions column -> group. Excluded unless the canton does not mention it.
# Pregnancy and immunodeficiency need a doctor everywhere, see DOCTOR_GROUPS
CANTON_GROUPS = {
    "healthy_requirement": "Not healthy",
    "no_particular_risk": "Particular vaccination risk",
    "contraindication": "Contraindication",
    "autoimmune_disease": "Autoimmune disease",
}


def source_of(rule):
    return {"title": rule["source_title"], "version": rule["source_version"],
            "url": rule["source_url"], "page": rule["page"], "passage": rule["passage"]}


# The cantonal table's rule in our words ('summary') and, where the canton has its own text,
# a word-for-word quote from it ('passage'). pharmaSuisse is a table of symbols: nothing to quote
def canton_sources(info):
    def source(prefix, summary):
        found = {"title": info[f"{prefix}_source_title"], "version": info[f"{prefix}_source_date"],
                 "url": info[f"{prefix}_source_url"], "page": None, "passage": None,
                 "summary": summary}
        if info["canton_passage"] and found["url"] == info["canton_source_url"]:
            found.update(passage=info["canton_passage"], page=info["canton_passage_page"],
                         passage_language=info["canton_passage_language"],
                         version=info["canton_passage_version"] or found["version"],
                         url=info["canton_passage_url"] or found["url"])
        return found

    sources = [source("rule", info["rule_note"] or info["general_conditions"])]
    if info["canton_source_url"] != info["rule_source_url"]:
        sources.append(source("canton", info["general_conditions"]))
    return sources


def check_permission(info, component, schedule, age, groups, given, allergy_sources=()):
    doctor_rules = {rule["trigger_condition"]: rule for rule in info["doctor_order_rules"]}
    action = schedule["rule"] and schedule["rule"]["action"]
    reasons, questions, sources = [], [], canton_sources(info)

    def needs_doctor(trigger):
        reasons.append(trigger)
        sources.append(source_of(doctor_rules[trigger]))

    counted = [dose for dose in given or [] if dose[1] not in NOT_COUNTED]
    # A booster is a follow-up dose by definition, even if the earlier doses of this
    # component are not on record (e.g. dTpa at 25 after dT doses only, plan p. 14)
    first_dose = not counted and action != "Booster"
    if component == POLIO:
        # Polio is only given in a combination with polio (dT-IPV): its own cantonal column
        if info["polio_allowance"] == "Not in cantonal list":
            reasons.append("Polio (IPV) is not on the cantonal list")
        elif info["polio_allowance"] == "Follow-up doses only" and first_dose:
            reasons.append("The canton only allows follow-up doses of polio (IPV)")
    elif info["pharmacy_allowance"] == "Not in cantonal list":
        reasons.append("Not in cantonal list")
    elif info["pharmacy_allowance"] == "Follow-up doses only" and first_dose:
        reasons.append("The canton only allows follow-up doses")
    if info["minimum_age"] is not None and age < info["minimum_age"]:
        reasons.append("Below the minimum age of the canton")

    unknown_status = schedule["reason"] == "Unknown vaccination status"
    if unknown_status:
        # D03 names no exception, so this holds for annual vaccines (influenza, COVID-19) too
        needs_doctor("Unknown vaccination status")
    if action == "Doctor decides":
        reasons.append(schedule["reason"])
    if allergy_sources:   # a known allergy is a contraindication to the product
        reasons.append(ALLERGY_REASON)
        sources += allergy_sources
    if action == "Catch-up" and component in ("Diphtheria-tetanus", POLIO):
        # Every catch-up of Table 4 completes the basic immunisation: missed boosters
        # are not caught up (plan p. 21, footnote **). Polio: only the basic immunisation
        # is caught up (POL-05), boosters are travel medicine
        needs_doctor("Catch-up of the primary immunisation against diphtheria, tetanus or polio")
    if component == "Diphtheria-tetanus" and (action == "Catch-up" or unknown_status):
        # Table 4 (plan p. 21) gives these doses as dT-IPV, i.e. with polio
        if info["polio_allowance"] == "Not in cantonal list":
            reasons.append("Polio (IPV) is not on the cantonal list")
        elif info["polio_allowance"] == "Follow-up doses only" and first_dose:
            reasons.append("The canton only allows follow-up doses of polio (IPV)")

    for trigger, group in DOCTOR_GROUPS.items():
        answer = belongs(group, groups)
        if answer:
            needs_doctor(trigger)
        elif answer is None:
            questions.append(group)
    for column, group in CANTON_GROUPS.items():
        # NULL = canton not classified, so ask as well
        if info[column] == "Not mentioned":
            continue
        answer = belongs(group, groups)
        if answer:
            reasons.append(group)
        elif answer is None:
            questions.append(group)

    if reasons:   # already decided, so nothing to ask
        return "NO_DOCTOR_NEEDED", reasons, [], sources
    return ("UNKNOWN" if questions else "YES"), [], questions, sources


# Where a pharmacy could give the dose if this canton needs a doctor.
# Same person and schedule, only the cantonal rules change. Pregnancy, an unknown
# vaccination status etc. need a doctor everywhere, so then the list is empty.
#   [{"canton": "BE", "canton_name": "Bern", "allowed": "YES" or "UNKNOWN", "questions": [...]}]
def other_cantons(canton, vaccine, component, schedule, age, groups, given, allergy_sources=()):
    found = []
    for row in QueryDatabase.rules_for_vaccine(vaccine):
        if row["canton"] == canton:
            continue
        info = QueryDatabase.vaccine_in_canton(row["canton"], vaccine)
        allowed, _, questions, _ = check_permission(info, component, schedule, age, groups, given,
                                                    allergy_sources)
        if allowed == "YES" and schedule["status"] == "INFO_MISSING":
            allowed = "UNKNOWN"   # never allow a dose that may not be due
        if allowed != "NO_DOCTOR_NEEDED":
            found.append({"canton": info["canton"], "canton_name": info["canton_name"],
                          "allowed": allowed, "questions": order_questions(questions)})
    return found


# ---------------------------------------------------------------------------
# Step 3b: which products, given the person's allergies? (Unisanté composition table)
#   allergies: ingredient codes (ingredients.code, e.g. "N" neomycin, "EGG"),
#              [] = no allergy, None = not asked
# ---------------------------------------------------------------------------

ALLERGY_REASON = "Every product contains something the person is allergic to"
ALLERGY_NOTE = "Allergy: only some products are suitable, see Products"


def known_allergies(allergies):
    if allergies is None:
        return None
    allergies = set(allergies)
    unknown = allergies - {row["code"] for row in QueryDatabase.ingredients()}
    if unknown:   # a typo must not hide an allergy
        raise ValueError(f"Unknown allergy code(s): {sorted(unknown)}")
    return allergies


# Every product for this component. suitable: True, False, or None (allergies not asked)
def check_products(component, allergies):
    products = []
    for product in QueryDatabase.products_for_component(component):
        found = [i["name_en"] for i in product["ingredients"]
                 if allergies and i["code"] in allergies]
        products.append({
            "names": product["names"], "manufacturer": product["manufacturer"],
            "vaccine_type": product["vaccine_type"],
            "ingredients": [i["name_en"] for i in product["ingredients"]],
            "allergens": found,
            "suitable": None if allergies is None else not found,
            "source": {"title": product["source_title"], "version": product["source_version"],
                       "url": product["source_url"], "page": product["page"],
                       "passage": f"{', '.join(product['names'])}: "
                                  f"{', '.join(i['name_fr'] for i in product['ingredients']) or '-'}"},
        })
    return products


# Sources that prove no product is left, [] if one is (or nothing is known)
def allergy_block(products, allergies):
    if not allergies or not products or any(p["suitable"] for p in products):
        return []
    return [p["source"] for p in products]


def product_notes(products, allergies):
    if not allergies:
        return []
    if not products:
        return ["The composition table lists no product for this vaccine: "
                "check the product information for the person's allergies"]
    # Fixed texts, so the UI can translate them. Which products: see answer["products"]
    if all(p["suitable"] for p in products) or not any(p["suitable"] for p in products):
        return []
    return [ALLERGY_NOTE]


# ---------------------------------------------------------------------------
# Step 4: the full answer
# ---------------------------------------------------------------------------

# No duplicates, and the wider question first ('Pregnant' before 'Pregnant, 2nd trimester')
def order_questions(questions):
    questions = list(dict.fromkeys(questions))
    return [q for q in questions if not set(with_wider(q)[1:]) & set(questions)]


# One answer per component, e.g. diphtheria-tetanus and pertussis. None = unknown canton/vaccine
def check_vaccine(canton, vaccine, birth_date, groups, doses, today=None, allergies=None):
    info = QueryDatabase.vaccine_in_canton(canton, vaccine)
    if info is None:
        return None
    today = today or date.today()
    age = age_on(birth_date, today)
    allergies = known_allergies(allergies)

    groups = dict(groups)
    if canton != "TI":   # risk area = all of Switzerland except Ticino
        groups.setdefault(TBE_AREA, True)
    if age > PREGNANCY_MAX_AGE:
        groups.setdefault("Pregnant or gave birth in the last 4 weeks", False)
    insurance = check_coverage(canton, vaccine, age, yes_groups(groups))

    components = {}
    for rule in info["schedule_rules"]:   # already sorted by priority
        components.setdefault(rule["component"], []).append(rule)

    answers = []
    for component, rules in components.items():
        schedule = check_schedule(component, rules, birth_date, groups, doses, today)
        rule, status = schedule["rule"], schedule["status"]
        questions = schedule["questions"]
        products = check_products(component, allergies)
        blocked = allergy_block(products, allergies)
        # Without a rule, show every passage that was checked
        sources = [source_of(r) for r in ([rule] if rule else rules)]
        sources = [s for i, s in enumerate(sources) if s not in sources[:i]]

        # The permission only matters if a dose could be given now
        allowed, doctor_reasons = None, []
        if questions:
            allowed = "UNKNOWN"
        elif status != "UP_TO_DATE" or (rule and rule["action"] == "Optional"):
            allowed, doctor_reasons, questions, more = check_permission(
                info, component, schedule, age, groups, doses.get(component), blocked)
            sources += more
            if allowed == "YES" and status == "INFO_MISSING":
                allowed = "UNKNOWN"   # never allow a dose that may not be due
        # None = not needed, [] = a doctor is needed in every canton
        elsewhere = None
        if allowed == "NO_DOCTOR_NEEDED":
            elsewhere = other_cantons(canton, vaccine, component, schedule, age, groups,
                                      doses.get(component), blocked)

        conflicts = [rule["conflict"]] if rule and rule["conflict"] else []
        # Polio has no cantonal column of its own: polio_allowance is from pharmaSuisse only
        if allowed and component != POLIO and info["pharmacy_allowance"] != info["pharmasuisse_allowance"]:
            conflicts.append(f"Canton: {info['pharmacy_allowance']}. "
                             f"pharmaSuisse overview: {info['pharmasuisse_allowance']}")
        # Cantonal payment texts (canton_conditions.payment_prescription) are not compared: only the
        # rules from 2027 apply, and from 1 January 2027 the KLV decides payment (pharmacists may bill
        # insured vaccinations without a doctor's order). The GE and TI texts are older rules
        notes = [n for n in (rule and rule["note"], allowed and info["rule_note"]) if n]
        if allowed and (info["special_permit"] or "").startswith("Yes"):
            notes.append("The pharmacy needs a permit from the cantonal department")
        if allowed:
            notes += product_notes(products, allergies)

        answers.append({
            "vaccine": vaccine, "component": component, "status": status,
            "due": None if status == "INFO_MISSING" else status != "UP_TO_DATE",
            "next_dose_date": schedule["next_dose_date"],
            "reason": schedule["reason"],
            # age, risk, booster or catch_up: kind of rule behind a dose that is due (patient handout)
            "recommended_because": recommended_because(rule, status),
            "pharmacy_allowed": allowed,   # None = nothing to give now
            "doctor_reasons": doctor_reasons,
            "other_cantons": elsewhere,
            "questions": order_questions(questions),
            "calculation": schedule["calculation"],
            # Original text of the rule named in 'calculation'
            "rule_source": source_of(rule) if rule else None,
            "notes": notes,
            "conflicts": conflicts,
            "where_to_check": sources if status == "INFO_MISSING" and not questions else [],
            # A dose dated today is in the record, e.g. given at this visit
            "given_today": any(day == today for day, _ in doses.get(component) or []),
            "insurance": insurance,
            "insurance_status": insurance_status(insurance, component, groups),
            # When insurance pays by age: from (not yet) and until (stops later)
            **dict(zip(("insurance_from", "insurance_until"),
                       insurance_dates(info["klv_rules"], component, groups, birth_date, today))),
            # What is in each product, and which ones the person's allergies rule out
            "products": products,
            "sources": sources,
        })
    return answers


# ---------------------------------------------------------------------------
# Step 4b: may the doses due today be given at the same visit? (coadministration_rules)
#   Decided per pair of vaccinations from the kind of vaccine (live or not), never guessed:
#   a pair no rule covers stays UNKNOWN and the pharmacist checks the product information
# ---------------------------------------------------------------------------

DUE = ("BOOSTER_DUE", "CATCH_UP_NEEDED")
SHINGLES, RSV = "Herpes zoster (shingles)", "RSV"
# The shingles rules count only the adjuvanted subunit vaccine (HZV rules), so a dose due now is that
# vaccine, never the live one, although the composition table lists both
SUBUNIT_ONLY = (SHINGLES,)
PRODUCT_INFO = {"title": "Swissmedicinfo: product information (Swissmedic)", "version": "current",
                "url": "https://www.swissmedicinfo.ch", "page": None, "passage": None,
                "summary": "Product information of each vaccine, incl. interactions and interval to other vaccines"}


# 'non-live', 'live', or None (no product data, or live and non-live products)
def vaccine_kind(component):
    if component in SUBUNIT_ONLY:
        return "non-live"
    kinds = {p["vaccine_type"] for p in QueryDatabase.products_for_component(component)}
    if not kinds:
        return None
    if kinds <= {"inactivated", "mrna"}:
        return "non-live"
    return "live" if kinds == {"live"} else None


def coadministration_sources(rules):
    return [{"title": r["source_title"], "version": r["source_version"], "url": r["source_url"],
             "page": r["page"], "passage": r["passage"]} for r in rules]


# None if fewer than two vaccinations are due today. Otherwise:
#   {"components": [...], "same_day": "YES" or "UNKNOWN",
#    "combined": [[a, b], ...]      one combination vaccine covers both (e.g. dTpa)
#    "unclear": [[a, b], ...]       no rule in the sources: check the product information
#    "notes": [...], "rules": ["CO-01", ...], "sources": [...]}
def check_together(answers, today):
    due = list(dict.fromkeys(a["component"] for a in answers if a["status"] in DUE
                             and a["next_dose_date"] and a["next_dose_date"] <= today))
    if len(due) < 2:
        return None
    rules = {r["id"]: r for r in QueryDatabase.coadministration_rules()}
    names = {c: {n for p in QueryDatabase.products_for_component(c) for n in p["names"]} for c in due}
    kinds = {c: vaccine_kind(c) for c in due}
    used, combined, unclear = [], [], []
    for i, a in enumerate(due):
        for b in due[i + 1:]:
            if names[a] & names[b]:
                combined.append([a, b])   # one shot, so nothing to give together
                continue
            pair, found = {a, b}, []
            if RSV in pair and pair & {"Influenza", "COVID-19"}:
                found.append("CO-04")
            elif None in (kinds[a], kinds[b]):
                unclear.append([a, b])
                continue
            elif kinds[a] == kinds[b] == "live":
                found.append("CO-02")
            else:   # both non-live, or one live and one non-live
                found.append("CO-01")
                if SHINGLES in pair and kinds[a] == kinds[b] == "non-live":
                    found.append("CO-03")
            used += found
    used = list(dict.fromkeys(used))
    applied = [rules[rule_id] for rule_id in sorted(used)]
    sources = coadministration_sources(applied) + ([PRODUCT_INFO] if unclear else [])
    return {"components": due, "same_day": "UNKNOWN" if unclear else "YES",
            "combined": combined, "unclear": unclear, "notes": [r["note"] for r in applied],
            "rules": [r["id"] for r in applied], "sources": sources}


# All vaccines of the canton, and every question still open. None = unknown canton
def check_person(canton, birth_date, groups, doses, vaccines=None, today=None, allergies=None):
    known = [row["vaccine"] for row in QueryDatabase.rules_for_canton(canton)]
    if not known:
        return None
    if not set(vaccines or known) <= set(known):   # a typo must not hide a vaccine
        raise ValueError(f"Unknown vaccine in {vaccines}. Known: {known}")
    today = today or date.today()
    answers = [answer for vaccine in vaccines or known
               for answer in check_vaccine(canton, vaccine, birth_date, groups, doses, today,
                                           allergies)]
    questions = order_questions([q for answer in answers for q in answer["questions"]])
    return {"reference_date": today, "answers": answers, "questions": questions,
            "together": check_together(answers, today),
            "patient": for_patient_explainer(answers, today)}


# ---------------------------------------------------------------------------
# Step 5: the same answers in the input format of the patient explainer
#   (patient_explainer/contract.py). Only renames and converts, decides nothing
# ---------------------------------------------------------------------------

# schedule_rules.component -> vaccine key in patient_explainer/vaccines.json
EXPLAINER_KEYS = {
    "Influenza": "influenza",
    "COVID-19": "covid19",
    "TBE (FSME)": "tbe",
    "Herpes zoster (shingles)": "shingles",
    "Pneumococcal": "pneumococcal",
    "Diphtheria-tetanus": "dt",
    "Pertussis": "pertussis",
    "Poliomyelitis": "polio",
    "Meningococci A, C, W, Y": "menacwy",
    "Meningococci B": "menb",
    "RSV": "rsv",
}


# Why the plan recommends a dose that is due, from the kind of rule that applies. None if nothing is due
def recommended_because(rule, status):
    if rule is None or status not in DUE:
        return None
    if rule["action"] == "Booster":
        return "booster"
    if rule["action"] == "Catch-up":
        return "catch_up"
    return "risk" if rule["risk_group"] else "age"


def for_patient_explainer(answers, today):
    results = []
    for answer in answers:
        key = EXPLAINER_KEYS.get(answer["component"])
        if key is None:   # fail loudly, a missing vaccine would hide a recommendation
            raise ValueError(f"No patient explainer key for {answer['component']!r}")
        sources = [{"doc": s["title"], "version": s["version"], "passage": s["passage"]}
                   for s in answer["sources"]]
        results.append({
            "vaccine": key,
            "status": answer["status"],
            "due": answer["due"],
            "next_dose_date": answer["next_dose_date"] and answer["next_dose_date"].isoformat(),
            # None = nothing to give now. 'UNKNOWN' never claims the pharmacy may vaccinate
            "pharmacy_allowed": answer["pharmacy_allowed"] or "UNKNOWN",
            "doctor_needed_flags": list(answer["doctor_reasons"]),
            "insurance": answer["insurance_status"],
            "insurance_from": answer["insurance_from"] and answer["insurance_from"].isoformat(),
            "insurance_until": answer["insurance_until"] and answer["insurance_until"].isoformat(),
            "given_today": answer["given_today"],
            "recommended_because": answer["recommended_because"],
            # Possible without a doctor (YES), or after the questions there (UNKNOWN):
            # either way the patient needs a new consultation in that canton
            "other_cantons": [c["canton"] for c in answer["other_cantons"] or []],
            "sources": [s for i, s in enumerate(sources) if s not in sources[:i]],
        })
    return {"reference_date": today.isoformat(), "results": results}


if __name__ == "__main__":
    # Fictional person
    person = check_person(
        canton="ZH", birth_date=date(1956, 5, 1), today=date(2027, 1, 15),
        groups={"Immunodeficiency": False, "Autoimmune disease": False, "Contraindication": False},
        doses={"TBE (FSME)": [(date(2015, 3, 1), None), (date(2015, 4, 1), None),
                              (date(2016, 1, 10), None)],
               "Influenza": [(date(2026, 11, 2), None)],
               "Herpes zoster (shingles)": []},
        vaccines=["TBE (FSME)", "Influenza", "Herpes zoster (shingles)"],
    )
    for answer in person["answers"]:
        print(f"{answer['component']}: {answer['status']}, next dose {answer['next_dose_date']}, "
              f"pharmacy: {answer['pharmacy_allowed']}")
        if answer["other_cantons"] is not None:
            print("    Possible without a doctor in:",
                  ", ".join(c["canton"] for c in answer["other_cantons"]) or "no other canton")
        for label, value in answer["calculation"]:
            print(f"    {label}: {value}")
    print("Still to ask:", person["questions"])
