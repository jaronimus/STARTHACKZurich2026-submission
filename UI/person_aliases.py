"""The shared person's details reach the language model only as aliases.

The model sees "dateOfBirth", "dose1.date" or "allergy1" instead of the values. It passes these
aliases to the tools, which use the real values, and the tools' answers about the person come back
with the personal values replaced by aliases again (e.g. "nextDoseDate.Influenza"). In its answer
the model writes an alias in curly braces, {dateOfBirth}; the server puts the value in only for
the pharmacist's screen, never for the model.

Aliased: date of birth, age, every dose of the vaccination record (type, date, product), the
allergies, the answered risk groups, and the dates the rule engine works out from them (next dose,
insurance from/until). Not aliased: the canton of the pharmacy and the rule engine's verdicts
(status, open questions, doctor's order reasons), which the model needs to answer at all.
"""
import copy
import json
import re
from datetime import date

ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
IN_TEXT = re.compile(r"\{([A-Za-z][\w.]*)\}")
CUT = re.compile(r"\{[\w.]*$")   # an alias the model has not finished writing yet
DERIVED = (("next_dose_date", "nextDoseDate"), ("insurance_from", "insuranceFrom"),
           ("insurance_until", "insuranceUntil"))

INSTRUCTIONS = """The pharmacist allowed you to use the person currently entered in the form.
Their personal details are hidden behind aliases; you never see the values, and must not guess them:
{profile}
- check_current_person runs the rule engine for this person: use it for questions about 'this person',
  'the patient', 'her' or 'him'. Its answer hides personal values behind
  aliases too, e.g. "nextDoseDate.Influenza" or "allergy1".
- To check a variation (another vaccine, an extra dose), call check_person and pass the aliases as
  values, e.g. birth_date="dateOfBirth", doses=["vaccinationRecord", {{"type": "Influenza", "date": null}}],
  allergies="allergies", groups="riskGroups". The tool uses the real values.
- To show a value to the pharmacist, write its alias in curly braces in your answer, e.g. "next dose
  from {{nextDoseDate.Influenza}}". The pharmacist sees the real value. Never write a value yourself."""


def shown(value):
    """A value as the pharmacist reads it"""
    if isinstance(value, str) and ISO.fullmatch(value):
        return f"{date.fromisoformat(value):%d.%m.%Y}"
    if isinstance(value, list):
        return "; ".join(shown(item) for item in value) or "-"
    if isinstance(value, dict):
        return ", ".join(shown(item) for item in value.values() if item is not None)
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "-" if value is None else str(value)


def slug(text):
    """'Herpes zoster (shingles)' -> 'HerpesZosterShingles'"""
    return "".join(word[:1].upper() + word[1:] for word in re.findall(r"[A-Za-z0-9]+", str(text)))


def age_on(birth, today):
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def date_pattern(day):
    """The ways a date is written: 2023-10-01, 01.10.2023, 1.10.2023, 01/10/2023"""
    forms = {day.isoformat(), f"{day:%d.%m.%Y}", f"{day.day}.{day.month}.{day.year}", f"{day:%d/%m/%Y}"}
    return re.compile(r"(?<!\d)(" + "|".join(re.escape(form) for form in forms) + r")(?!\d)")


class Aliases:
    """person: the form's /api/check data. allergy_names: allergy code -> name, as the products list them"""

    def __init__(self, person, allergy_names, today=None):
        self.values, self.display, self.dates = {}, {}, {}   # dates: ISO date -> alias, hidden everywhere
        self.allergens = {}   # allergen name in the products -> alias
        self.today = today or date.today()
        self.profile = self.add_person(person, allergy_names)

    def add(self, name, value, display=None):
        """Registers a value under an alias and returns the alias. A name taken by another value gets a number"""
        alias, number = name, 1
        while alias in self.values and self.values[alias] != value:
            number += 1
            alias = f"{name}_{number}"
        self.values[alias] = value
        self.display[alias] = shown(value) if display is None else display
        return alias

    def add_date(self, name, value):
        value = value.isoformat() if isinstance(value, date) else value
        alias = self.add(name, value)
        self.dates.setdefault(value, alias)
        return alias

    def add_person(self, person, allergy_names):
        profile = {"canton": person.get("canton"), "vaccines_to_check": person.get("vaccines") or "all"}
        birth = person.get("birth_date")
        if birth:
            profile["birth_date"] = self.add_date("dateOfBirth", birth)
            profile["age"] = self.add("age", age_on(date.fromisoformat(birth), self.today))

        record, doses = [], []
        for number, dose in enumerate(person.get("doses") or [], 1):
            entry = {"type": dose.get("type"), "date": dose.get("date") or None, "product": dose.get("product") or None}
            name = f"dose{number}"
            item = {"dose": self.add(name, entry, display=f"{entry['type']} ({shown(entry['date'])}"
                                     + (f", {entry['product']})" if entry["product"] else ")"))}
            item["type"] = self.add(f"{name}.type", entry["type"])
            item["date"] = self.add_date(f"{name}.date", entry["date"]) if entry["date"] else "unknown"
            if entry["product"]:
                item["product"] = self.add(f"{name}.product", entry["product"])
            record.append(item)
            doses.append(entry)
        profile["vaccination_record"] = self.add("vaccinationRecord", doses) if person.get("has_record") else (
            "not seen")
        if person.get("has_record"):
            profile["doses"] = record

        allergies = person.get("allergies")
        if allergies is None:
            profile["allergies"] = "not asked"
        else:
            each = []
            for number, code in enumerate(allergies, 1):
                alias = self.add(f"allergy{number}", code, display=allergy_names.get(code, code))
                self.allergens[allergy_names.get(code, code)] = alias
                each.append(alias)
            profile["allergies"] = {"all": self.add("allergies", list(allergies),
                                                    display=", ".join(self.display[a] for a in each) or "-"),
                                    "each": each}

        groups = person.get("groups") or {}
        each = [self.add(f"riskGroup{number}", {group: value}, display=f"{group}: {shown(value)}")
                for number, (group, value) in enumerate(groups.items(), 1)]
        profile["risk_groups"] = {"all": self.add("riskGroups", dict(groups),
                                                  display="; ".join(self.display[a] for a in each) or "-"),
                                  "each": each}
        return profile

    # --- To the model

    def hide_text(self, text):
        """Personal dates in free text (e.g. typed by the pharmacist) -> {alias}"""
        for day, alias in self.dates.items():
            text = date_pattern(date.fromisoformat(day)).sub("{" + alias + "}", text)
        return text

    def hide_error(self, text):
        """A tool's error message may repeat a value the model only knew by its alias"""
        text = self.hide_text(text)
        named = [(value, alias) for alias, value in self.values.items()
                 if isinstance(value, str) and len(value) > 1 and value not in self.dates]
        for value, alias in sorted(named, key=lambda pair: -len(pair[0])):
            text = text.replace(value, alias)
        return text

    def hide(self, value, key=None):
        if isinstance(value, dict):
            return {k: self.hide(v, k) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.hide(item) for item in value]
        if isinstance(value, date):
            value = value.isoformat()
        if isinstance(value, str) and key != "reference_date":   # today is no personal detail
            return self.dates[value] if value in self.dates else self.hide_text(value)
        return value

    def hide_check(self, result):
        """The rule engine's answer (chat.short_check) about this person, its personal values as aliases"""
        result = copy.deepcopy(result)
        for answer in result["answers"]:
            for field, prefix in DERIVED:
                if answer.get(field):
                    answer[field] = self.add_date(f"{prefix}.{slug(answer['component'])}", answer[field])
            for product in answer.get("products", []):
                product["allergens"] = [self.allergens.get(name) or self.add("allergen", name)
                                        for name in product["allergens"]]
        return self.hide(result)

    def prompt(self):
        return INSTRUCTIONS.format(profile=json.dumps(self.profile, ensure_ascii=False))

    # --- From the model

    def resolve(self, value):
        """Tool arguments: every alias (with or without braces) -> its value. An alias of a list
        inside a list adds its items, e.g. doses=["vaccinationRecord", {...}]"""
        if isinstance(value, str):
            name = value.strip().strip("{}").strip()
            return copy.deepcopy(self.values[name]) if name in self.values else value
        if isinstance(value, list):
            items = []
            for item in value:
                resolved = self.resolve(item)
                if isinstance(item, str) and isinstance(resolved, list):
                    items.extend(resolved)
                else:
                    items.append(resolved)
            return items
        if isinstance(value, dict):
            return {key: self.resolve(item) for key, item in value.items()}
        return value

    def reveal(self, text, partial=False):
        """The answer for the pharmacist's screen: {alias} -> value"""
        if partial:
            text = CUT.sub("", text)
        return IN_TEXT.sub(lambda match: self.display.get(match.group(1), match.group(0)), text)
