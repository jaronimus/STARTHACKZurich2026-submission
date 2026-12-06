"""Chat assistant (UI/chat.py): medical answers only from tools. The language model is replaced by a script."""

import json
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "UI"))

import server  # noqa: E402
import chat  # noqa: E402

QUESTION = [{"role": "user", "content": "Who gets the flu vaccine paid?"}]


def call(name, **arguments):
    return {"id": f"call-{name}", "type": "function",
            "function": {"name": name, "arguments": json.dumps(arguments)}}


class Script:
    """Answers with the next prepared message and keeps what it was sent"""

    def __init__(self, *replies):
        self.replies, self.sent = list(replies), []

    def __call__(self, messages, tools):
        self.sent.append((json.loads(json.dumps(messages)), [t["function"]["name"] for t in tools]))
        return self.replies.pop(0)


def assistant(script):
    return chat.Assistant(server.check, server.DOSE_TYPES, send=script)


class TestRule(unittest.TestCase):
    def test_medical_answer_without_tool_is_refused(self):
        script = Script(
            {"tool_calls": [call("answer", text="Everyone from 65.", medical=True)]},
            {"tool_calls": [call("insurance_coverage", vaccine="influenza")]},
            {"tool_calls": [call("answer", text="From 65 years (KLV p. 6).", medical=True)]},
        )
        result = assistant(script).reply(QUESTION)
        self.assertEqual(result["text"], "From 65 years (KLV p. 6).")
        self.assertEqual(result["tools"], ["insurance_coverage"])
        self.assertTrue(any("KLV" in s["title"] for s in result["sources"]))
        refusal = script.sent[1][0][-1]
        self.assertEqual(refusal["role"], "tool")
        self.assertTrue(refusal["content"].startswith("Refused"))

    def test_plain_text_without_tools_never_reaches_the_pharmacist(self):
        script = Script({"content": "Everyone from 65."}, {"content": "Everyone from 65, trust me."})
        result = assistant(script).reply(QUESTION)
        self.assertEqual(result["text"], chat.NO_SOURCE)
        self.assertEqual(result["sources"], [])

    def test_greeting_without_tools_is_marked(self):
        script = Script({"tool_calls": [call("answer", text="Hello!", medical=False)]})
        result = assistant(script).reply([{"role": "user", "content": "Hi"}])
        self.assertEqual(result, {"text": "Hello!", "medical": False, "contraindication": False, "ended": False,
                                  "privacy": None, "forget": False, "sources": [], "tools": [], "history": "Hello!",
                                  "cards": [], "context": {"vaccine": None, "products": []}})

    def test_referral_to_a_doctor_ends_the_conversation(self):
        script = Script({"tool_calls": [call("doctor_order_rules")]},
                        {"tool_calls": [call("answer", text="**A doctor must be consulted:** pregnancy.",
                                             medical=True, see_doctor=True)]})
        result = assistant(script).reply(QUESTION)
        self.assertTrue(result["ended"])
        later = QUESTION + [{"role": "assistant", "content": result["history"], "ended": True},
                            {"role": "user", "content": "And the flu shot?"}]
        with self.assertRaisesRegex(ValueError, "ended"):
            assistant(Script()).reply(later)

    def test_referral_text_ends_the_conversation_without_the_flag(self):
        for text in ("**A doctor must be consulted: pregnancy.** Per the KLV ...",
                     "**Eine Ärztin oder ein Arzt muss konsultiert werden:** Schwangerschaft.",
                     "**Un médecin doit être consulté :** grossesse."):
            with self.subTest(text=text):
                script = Script({"tool_calls": [call("doctor_order_rules")]},
                                {"tool_calls": [call("answer", text=text, medical=True)]})
                self.assertTrue(assistant(script).reply(QUESTION)["ended"])
        # A plain-text answer after the tools is checked the same way
        script = Script({"tool_calls": [call("doctor_order_rules")]},
                        {"content": "**A doctor must be consulted:** pregnancy."})
        self.assertTrue(assistant(script).reply(QUESTION)["ended"])

    def test_rule_question_about_doctors_orders_does_not_end(self):
        script = Script({"tool_calls": [call("doctor_order_rules")]},
                        {"tool_calls": [call("answer", text="**In ZH a doctor's order is needed for:**\n"
                                             "- pregnancy (refer to a doctor)", medical=True)]})
        self.assertFalse(assistant(script).reply(QUESTION)["ended"])

    def test_referral_without_tools_gets_the_fixed_text(self):
        script = Script({"tool_calls": [call("answer", text="She has myocarditis, give X.", medical=True,
                                             see_doctor=True)]})
        result = assistant(script).reply(QUESTION, language="de")
        self.assertEqual(result["text"], chat.DOCTOR["de"])
        self.assertTrue(result["ended"])

    def test_contraindication_is_flagged(self):
        script = Script({"tool_calls": [call("products", component="Influenza")]},
                        {"tool_calls": [call("answer", text="**Do not vaccinate**", medical=True,
                                             contraindication=True)]})
        self.assertTrue(assistant(script).reply(QUESTION)["contraindication"])

    def test_privacy_notice(self):
        events = []
        script = Script({"tool_calls": [call("answer", text="Hi", medical=False)]},
                        {"tool_calls": [call("answer", text="Hi", medical=False)]})
        assistant(script).reply(QUESTION, on_event=events.append)
        self.assertEqual(events, [])
        self.assertEqual(assistant(script).reply(QUESTION, person=PERSON, on_event=events.append)["privacy"],
                         "shared")
        self.assertEqual(events, [{"privacy": "shared"}])

    def test_personal_details_are_never_sent(self):
        for messages in ([{"role": "user", "content": "She is 72 years old, born 03.04.1954. Flu shot?"}],
                         [{"role": "user", "content": "Frau Meier, Bahnhofstrasse 12, 8001 Zürich"}],
                         # also when an earlier question carried them
                         [{"role": "user", "content": "Patient is female"},
                          {"role": "assistant", "content": "..."}, QUESTION[0]]):
            script = Script()   # the model is never asked
            for person in (None, PERSON):
                result = assistant(script).reply(messages, language="de", person=person)
                self.assertEqual(result["text"], chat.BLOCKED["de"])
                self.assertEqual(result["privacy"], "blocked")
                self.assertTrue(result["forget"])
            self.assertEqual(script.sent, [])

    def test_privacy_patterns_for_the_page(self):
        setup = server.setup()["privacy"]
        self.assertEqual(len(setup), len(chat.PRIVACY))
        self.assertTrue(all({"kind", "pattern", "ignore_case"} <= set(p) for p in setup))

    def test_request_to_save_is_refused_without_the_model(self):
        for text, language in (("Please save her allergies for next time", "en"),
                               ("Can you remember that he is diabetic?", "en"),
                               ("Kannst du dir das Geburtsdatum merken?", "de"),
                               ("Pouvez-vous enregistrer ses données ?", "fr"),
                               ("Puoi salvare questi dati?", "it")):
            script = Script()   # the model is never asked
            result = assistant(script).reply([{"role": "user", "content": text}], language=language)
            self.assertEqual(result["text"], chat.STORAGE[language], text)
            self.assertTrue(result["forget"])
            self.assertEqual(script.sent, [])
        for text in ("Can you remember which vaccines need a doctor's order?", "Is my data stored?",
                     "Who gets the flu vaccine paid?", "Should the dose be recorded in the booklet?"):
            self.assertFalse(chat.storage_request(text), text)

    def test_model_flags_a_request_to_save(self):
        script = Script({"tool_calls": [call("answer", text="Saved!", medical=False, storage_request=True)]})
        result = assistant(script).reply([{"role": "user", "content": "Keep her details on file"}])
        self.assertEqual(result["text"], chat.STORAGE["en"])
        self.assertTrue(result["forget"])

    def test_personal_details_in_text(self):
        for text, kind in (
                ("born 1.2.1950", "birth_date"), ("82 Jahre alt", "age"), ("a 70-year-old", "age"),
                ("1954-04-03", "birth_date"), ("756.1234.5678.97", "id"), ("anna@example.ch", "contact"),
                ("079 123 45 67", "contact"), ("elle a 80 ans", "age"), ("3 April 1954", "birth_date"),
                ("Geburtsdatum: siehe Karte", "birth_date"), ("date de naissance : voir carte", "birth_date"),
                ("DOB: in the form", "birth_date"), ("Jahrgang 1960", "birth_date"),
                ("nata nel 1950", "birth_date"),
                ("Mrs Smith wants the flu shot", "name"), ("Frau Müller fragt nach FSME", "name"),
                ("Bei Herrn Keller?", "name"), ("Madame Dupont", "name"), ("Signora Rossi", "name"),
                ("Her name is Anna", "name"), ("Name: Peter", "name"), ("Sie heisst Lara", "name"),
                ("the patient is called Tom", "name"), ("elle s'appelle Marie", "name"),
                ("Bahnhofstrasse 12", "address"), ("rue de Lausanne 5", "address"), ("via Roma 3", "address"),
                ("8001 Zürich", "address"), ("Lives in 3011 Bern, TBE?", "address"),
                ("12 Baker Street", "address"), ("Adresse: Seefeld", "address"), ("wohnhaft in Thun", "address"),
                ("Patient is female", "sex"), ("männlich, Diabetes", "sex"), ("Geschlecht: w", "sex"),
                ("sexe : féminin", "sex"),
                # dates in other formats
                ("03-04-1954", "birth_date"), ("03 04 1954", "birth_date"), ("1954/04/03", "birth_date"),
                ("1954.4.3", "birth_date"), ("04/1954", "birth_date"), ("4.1954", "birth_date"),
                ("03041954", "birth_date"), ("030454", "birth_date"), ("19540403", "birth_date"),
                ("*1954", "birth_date"), ("3rd of April 1954", "birth_date"), ("April 3, 1954", "birth_date"),
                ("April 3rd", "birth_date"), ("3. April", "birth_date"), ("1er mars", "birth_date"),
                ("12 maggio 2019", "birth_date"), ("März 2020", "birth_date"), ("3 Apr. 54", "birth_date"),
                ("Sept 2001", "birth_date"), ("born '54", "birth_date"), ("Jg 60", "birth_date"),
                ("1 January 2027", "birth_date"),
                # names without a title
                ("Anna Keller, flu shot?", "name"), ("Is Müller due for TBE?", "name"), ("Jean-Pierre?", "name"),
                ("Hat Luca alle Impfungen?", "name"), ("GIULIA ROSSI", "name"), ("Ayşe hat Fieber", "name"),
                ("für Krasniqi", "name")):
            self.assertIn(kind, chat.personal_in(text), text)
        for text in ("Who gets the flu vaccine paid?", "TBE booster every 10 years?", "Dose 2 after 4 weeks",
                     "Rappel tous les 10 ans ?", "Ab 65 Jahren bezahlt?", "Dose 2 may be given after 4 weeks?",
                     "HPV schedule 0-1-6 months?", "Can she get Shingrix?", "Will he need a booster?",
                     "May I give Boostrix and Fluad together?", "Art. 12a KLV?", "The decision 2027?",
                     "Vogelgrippe und Tollwut vom Fuchs?", "Is the Gardasil 9 schedule 2 or 3 doses?",
                     "Vaxelis, Infanrix hexa, Priorix-Tetra, Prevenar 20?", "Kostet die Impfung 25 Franken?",
                     "Herpes zoster (fuoco di Sant'Antonio)?", "Esclusi: persone di meno di 16 anni?",
                     "Vacciné il y a 2 ans, rappel ?", "Catch-up until the 20th birthday?",
                     "Neutropenie (<1000 Neutrophile/µl) während 1 Woche?", "What if the date of birth is unknown?",
                     "Which address do I send the form to?", "Ist das Geburtsdatum nötig?",
                     "Darf eine schwangere Frau gegen Grippe geimpft werden?", "Die Frau Impfung?",
                     "Is a vaccine called Boostrix available?", "Product name: Boostrix", "What is the birth dose?",
                     "Kann ich nach der Geburt impfen?", "Is HPV paid in ZH?", "Wo ist die Liste?",
                     "Gibt es Regeln in 2027 KLV?", "Can a pharmacy in Geneva vaccinate?", "Fr. 25 for the shot?",
                     "Which vaccines need a doctor's order in VD?", "Influenza via the pharmacy?",
                     "Rappel DTP chez l'adulte ?", "Vaccino antinfluenzale dai 65 anni?"):
            self.assertEqual(chat.personal_in(text), [], text)

    def test_tool_error_goes_back_to_the_model(self):
        script = Script(
            {"tool_calls": [call("schedule_rules", vaccine="Yellow fever")]},
            {"tool_calls": [call("answer", text="Every 10 years.", medical=True)]},
            {"content": "Every 10 years."}, {"content": "Every 10 years."},
        )
        result = assistant(script).reply(QUESTION)
        self.assertTrue(script.sent[1][0][-1]["content"].startswith("Error: Unknown vaccine"))
        self.assertTrue(script.sent[2][0][-1]["content"].startswith("Refused"))   # a failed tool is no source
        self.assertEqual(result["text"], chat.NO_SOURCE)

    def test_person_tool_only_when_shared(self):
        script = Script({"tool_calls": [call("answer", text="Hi", medical=False)]},
                        {"tool_calls": [call("answer", text="Hi", medical=False)]})
        assistant(script).reply(QUESTION)
        self.assertNotIn("check_current_person", script.sent[0][1])
        person = {"canton": "ZH", "birth_date": "1950-03-01", "has_record": False, "groups": {},
                  "allergies": None, "doses": [], "vaccines": ["Influenza"]}
        assistant(script).reply(QUESTION, person=person)
        self.assertIn("check_current_person", script.sent[1][1])


PERSON = {"canton": "ZH", "birth_date": "1950-01-12", "has_record": True,
          "groups": {"Chronic condition (influenza list)": True}, "allergies": ["EGG", "N"],
          "doses": [{"type": "Influenza", "date": "2023-10-01", "product": None},
                    {"type": "Herpes zoster (shingles)", "date": "2026-11-20",
                     "product": "Adjuvanted subunit vaccine"}],
          "vaccines": []}
# What the model must never see: the values themselves, in any of the ways a date is written
SECRETS = ("1950-01-12", "12.01.1950", "2023-10-01", "01.10.2023", "2026-11-20", "20.11.2026",
           "Adjuvanted subunit vaccine", "neomycin", "avian (egg) protein", '"EGG"',
           "Chronic condition (influenza list)\": true")


class TestAliases(unittest.TestCase):
    def sent_text(self, script):
        return json.dumps([messages for messages, _ in script.sent], ensure_ascii=False)

    def assertHidden(self, text):
        for secret in SECRETS:
            self.assertNotIn(secret, text)

    def test_model_sees_only_aliases(self):
        script = Script(
            {"tool_calls": [call("check_current_person", vaccines=["Influenza", "Herpes zoster"])]},
            {"tool_calls": [call("answer", medical=True, text="Born {dateOfBirth}. Flu due since "
                                 "{nextDoseDate.Influenza}; last shingles dose {dose2.date}. Allergic to {allergy1}.")]},
        )
        question = [{"role": "user", "content": "Is she due for the flu shot?"}]
        result = assistant(script).reply(question, person=PERSON)
        sent = self.sent_text(script)
        self.assertHidden(sent)
        self.assertIn("dateOfBirth", sent)
        self.assertIn("nextDoseDate.Influenza", sent)
        self.assertRegex(result["text"], r"^Born 12\.01\.1950\. Flu due since \d\d\.\d\d\.\d{4}; last shingles "
                                         r"dose 20\.11\.2026\. Allergic to avian \(egg\) protein\.$")
        self.assertIn("{dateOfBirth}", result["history"])   # what goes back to the model next turn

    def test_tools_take_aliases(self):
        script = Script(
            {"tool_calls": [call("check_person", canton="ZH", birth_date="dateOfBirth", vaccines=["Influenza"],
                                 doses=["vaccinationRecord", {"type": "Influenza", "date": None}],
                                 allergies="allergies", groups=["riskGroup1"])]},
            {"tool_calls": [call("answer", text="Done.", medical=True)]},
        )
        assistant(script).reply(QUESTION, person=PERSON)
        output = json.loads(script.sent[1][0][-1]["content"])
        self.assertEqual(output["answers"][0]["component"], "Influenza")
        self.assertTrue(all(allergen.startswith("allergy") for product in output["answers"][0]["products"]
                            for allergen in product["allergens"]))
        self.assertHidden(self.sent_text(script))

    def test_streamed_answer_is_revealed_but_not_cut_aliases(self):
        aliases = chat.Aliases(PERSON, {"EGG": "avian (egg) protein"}, today=date(2026, 12, 5))
        self.assertNotIn("1950", json.dumps(aliases.profile))
        self.assertEqual(aliases.reveal("Born {dateOfB", partial=True), "Born ")
        self.assertEqual(aliases.reveal("Age {age}, {riskGroup1}"),
                         "Age 76, Chronic condition (influenza list): yes")
        self.assertEqual(aliases.reveal("{unknown}"), "{unknown}")

    def test_without_sharing_nothing_changes(self):
        script = Script({"tool_calls": [call("answer", text="{dateOfBirth}", medical=False)]})
        self.assertEqual(assistant(script).reply(QUESTION)["text"], "{dateOfBirth}")


def events(*deltas):
    """Lines as a streaming chat completions API sends them"""
    lines = [f"data: {json.dumps({'choices': [{'delta': delta}]})}\n".encode() for delta in deltas]
    return lines + [b"\n", b"data: [DONE]\n"]


def piece(arguments, **first):
    return {"tool_calls": [{"index": 0, "id": first.get("id"),
                            "function": {"name": first.get("name"), "arguments": arguments}}]}


class TestStreaming(unittest.TestCase):
    def test_answer_grows_and_the_call_is_put_together(self):
        shown = []
        message = chat.read_stream(events(piece('{"text": "Ab ', id="1", name="answer"), piece('65 J\\u00'),
                                          piece('e4hren", "medical": true}')), shown.append)
        self.assertEqual(shown, ["Ab ", "Ab 65 J", "Ab 65 J\u00e4hren"])
        arguments = json.loads(message["tool_calls"][0]["function"]["arguments"])
        self.assertEqual(arguments, {"text": "Ab 65 J\u00e4hren", "medical": True})

    def test_partial_text_with_cut_escapes(self):
        self.assertEqual(chat.partial_text('{"text": "a\\'), "a")
        self.assertEqual(chat.partial_text('{"text": "say \\"hi\\"\\nnow'), 'say "hi"\nnow')
        self.assertEqual(chat.partial_text('{"text": "x \\ud83d'), "x ")
        self.assertEqual(chat.partial_text('{"medical": true'), "")

    def test_nothing_is_streamed_before_a_tool_result(self):
        streamed = []
        replies = [{"tool_calls": [call("answer", text="Everyone.", medical=True)]},
                   {"tool_calls": [call("insurance_coverage", vaccine="influenza")]},
                   {"tool_calls": [call("answer", text="From 65.", medical=True)]}]

        def send(messages, tools, on_text=None):
            streamed.append(on_text is not None)
            return replies.pop(0)

        chat.Assistant(server.check, server.DOSE_TYPES, send=send).reply(QUESTION, on_text=print)
        self.assertEqual(streamed, [False, False, True])


class TestTools(unittest.TestCase):
    def setUp(self):
        self.assistant = assistant(Script())

    def test_every_data_tool_runs(self):
        cases = [("reference_lists", {}), ("pharmacy_rules", {"canton": "zh"}),
                 ("pharmacy_rules", {"canton": "Zürich", "vaccine": "TBE"}),
                 ("vaccine_in_all_cantons", {"vaccine": "RSV"}), ("insurance_coverage", {"vaccine": "COVID-19"}),
                 ("schedule_rules", {"vaccine": "Pneumococcal"}), ("doctor_order_rules", {}),
                 ("coadministration_rules", {}), ("products", {"component": "Pertussis"}),
                 ("vaccine_information", {"vaccine": "shingles", "language": "de"})]
        for name, arguments in cases:
            with self.subTest(name):
                value = self.assistant.run(name, arguments, None)
                self.assertTrue(value)
                if name != "reference_lists":   # every fact can be traced to a document
                    self.assertTrue(chat.sources_in(value, []))

    def test_check_person_by_age(self):
        result = self.assistant.run("check_person", {"canton": "BE", "age": 70, "vaccines": ["Influenza"],
                                                     "doses": [{"type": "influenza", "date": "2020-10-01"}]},
                                    None)
        self.assertEqual(result["answers"][0]["component"], "Influenza")
        self.assertIn("assumed_birth_date", result)
        self.assertNotIn("calculation", result["answers"][0])

    def test_birth_date_for_age(self):
        today = date(2026, 12, 5)
        for age in (0, 1, 70):
            born = chat.birth_date_for(age, today)
            self.assertEqual(server.tree.age_on(born, today), age)


if __name__ == "__main__":
    unittest.main()
