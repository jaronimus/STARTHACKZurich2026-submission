"""Chat assistant for the pharmacist: answers questions by calling the rule database and the rule engine.

Every medical answer must come from a tool. The model has no other source: it may only answer
from what the tools returned in the same turn, and the server enforces this (see Assistant.reply).
The answer is streamed to the page while the model writes it, but only after a tool has returned.
The page shows which sources each answer is based on.

Any OpenAI-compatible chat completions API works (OpenAI, Azure OpenAI, vLLM, Ollama, LM Studio, ...):
    LLM_BASE_URL   default https://api.openai.com/v1   (e.g. http://localhost:11434/v1 for Ollama)
    LLM_API_KEY    the key, if the API needs one
    LLM_MODEL      default gpt-4.1-mini

The chat is off unless LLM_API_KEY or LLM_BASE_URL is set. What the pharmacist types is sent to
that API, unless it contains personal details (name, date of birth, age, address, sex, ...): such a
question is not sent at all (see PRIVACY). The person on screen is only used when the pharmacist allows it, and even then the model
never sees their personal values, only aliases (see person_aliases.py).
"""
import http.client
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # project root: Core, patient_explainer

from Core import QueryDatabase as db  # noqa: E402
import copilot  # noqa: E402
from patient_explainer.explainer import load_meta  # noqa: E402
from person_aliases import Aliases  # noqa: E402

BASE_URL = os.environ.get("LLM_BASE_URL", "https://api.tokenfactory.us-north1.nebius.com/v1/").rstrip("/")
API_KEY = os.environ.get("LLM_API_KEY", "")
MODEL = os.environ.get("LLM_MODEL", "zai-org/GLM-5.3-Flash")
ENABLED = bool(API_KEY or os.environ.get("LLM_BASE_URL"))

MAX_ROUNDS = 8          # tool rounds per question
MAX_TOOL_TEXT = 14000   # characters of one tool result sent to the model
HISTORY = 12            # earlier messages kept

NO_SOURCE = ("I can only answer from the vaccination rule database, and I found nothing there for this "
             "question. Please check the official sources (BAG vaccination plan, KLV, cantonal rules).")

LANGUAGES = {"de": "German", "fr": "French", "it": "Italian", "en": "English"}

SYSTEM = """You are the assistant of the Vaccine Navigator, a tool for pharmacists in Switzerland.
Today is {today}. Answer in {language}, short and plain, for a pharmacist at the counter.

Strict rules:
1. Every medical or legal fact (schedules, who is due, intervals, doses, products, ingredients, side effects,
   insurance coverage, cantonal permissions, doctor's orders, co-administration) must come from the tool
   results of this turn. Never use your own knowledge for these, not even to fill a gap, and never guess.
   Call the tools first, every turn, even if an earlier message already answered something similar.
2. If the tools return nothing that answers the question, say that the database does not contain it.
3. Name the source of each fact briefly (document and page or rule ID when the tool gives them).
4. You do not decide whether to vaccinate. The pharmacist decides; the rule engine's answer
   (check_person, check_current_person) is the reference. Report its status, open questions and reasons.
5. Finish every turn by calling the tool `answer`. Set medical=true whenever the answer contains any
   medical or legal content. Only greetings or questions about how to use the tool are medical=false.
6. Answer only what was asked. Leave out everything the tools returned that the question did not ask
   about (other vaccines, other cantons, other groups, background, tips) and offer no follow-ups.
7. Never ask for personal details (name, birth date, age, address, health data, vaccination record).
   If the answer depends on the person, give the rule for each case that matters instead
   (e.g. "under 65: ..., from 65: ...").
8. Contraindications: if the tool results show that a vaccine or product must not be given (a
   contraindication, an allergen the person is allergic to, a live vaccine where it is excluded), open
   the answer with it in bold as an unmistakable prohibition, e.g. "**Do not vaccinate: ...**", and set
   contraindication=true. Never soften it ("may", "consider", "possibly", "ideally"). Only for the vaccine or
   products this answer is about: once a product was excluded, a later answer about another product does not
   repeat it.
9. Doctor: if the person in question must be seen by a doctor (the tools say a doctor's order or
   medical assessment is needed for them, e.g. doctor_reasons, pregnancy (also when it is possible or
   unknown), immunodeficiency, or the question is about symptoms, an acute illness, a reaction or a
   treatment), open the answer with
   "**A doctor must be consulted: ...**" and the reason, and set see_doctor=true. The conversation ends
   with this answer. Do not set it for general questions about the rules (e.g. "when is a doctor's
   order needed in ZH?").
10. You never save, store, remember or note personal information, for later or for anyone. If asked to,
   do not do it and do not repeat the details: call answer with storage_request=true (the text is
   replaced by a polite refusal that reminds the pharmacist to keep health information private).

Copilot (decision support for one vaccination of the person in the form; tools assess_vaccination,
compare_vaccine_products, sl_reimbursement). They override rule 6 for these requests:
11. "I would like to give this patient <vaccine>" (or similar): call assess_vaccination, then answer with: the
   eligibility class and its reasons in one or two sentences; then separately the recommendation (rule engine
   status), whether the pharmacy may give it, and insurance; then the products (suitable / to verify /
   unsuitable, with the reason for each unsuitable one) and the 2-3 key differences that matter for this person.
   If follow_up_questions is not empty, ask exactly these questions (they are answered in the form, not in the
   chat) and do not call the person eligible. Show every conflict.
12. Differences between products: call compare_vaccine_products for the vaccine and products of the conversation
   context. Start with "Key differences:" and the most patient-relevant ones first. Recommend one product over
   another only where the tool's recommendation says so, with its source; otherwise say the choice is the
   pharmacist's.
13. Prices, reimbursement, "is X reimbursed", "how much": call sl_reimbursement (all products of the context
   when the pharmacist says "all", "them", "all options"). Give price, pack, SL status and limitation result
   per product. Keep apart: the vaccine price (SL), the pharmacy's administration fee (not in the SL) and the
   out-of-pocket amount (unknown: deductible and cost share). Never say that insurance will pay for certain.
   Mention each warning about outdated data.
14. Never state a product fact (dose, age approval, adjuvant, excipient, price, limitation) the tools did not
   return; say "not stated in the verified sources" instead. A product without composition data is NOT
   allergen-free. The page shows the tool data as cards and tables next to your answer: keep your text short.
15. Every assessment ends with: professional verification is required before vaccinating.
{context}
Format: Markdown is shown formatted: use **bold** for the key point, short "- " lists, no tables, no headings.
Names: tools need the exact canton codes, vaccine names and components; call reference_lists if unsure.
A person's age: check_person needs a birth date; if only an age is known, pass age instead.
{person}"""

PERSON_OFF = ("You cannot see the person entered in the form. Do not ask for their details: if the question "
              "is about them, give the general rule and the cases it depends on, and say that ticking \"Share "
              "this person's details\" below the chat lets you check the person (their details stay hidden "
              "behind placeholders). compare_vaccine_products and sl_reimbursement work without the person too.")

# Copilot tools (UI/copilot.py): their results also become cards on the page, and they set the context
COPILOT_TOOLS = [
    ("assess_vaccination", "Copilot, for the person in the form: is this person eligible for the vaccine "
     "(eligible / with precautions / contraindicated / insufficient information), with reasons and the follow-up "
     "questions, kept apart from the vaccination recommendation, the pharmacy permission and insurance. Also sorts "
     "the products into suitable / to verify / unsuitable.",
     {"vaccine": ("string", "Vaccine name, e.g. Influenza")}),
    ("compare_vaccine_products", "Copilot: the vaccine products of a vaccine compared (technology, dose, age "
     "approval, adjuvant, composition and allergens, live or not, SL limitation), filtered for the person in the "
     "form if shared, with the key differences and any recommendation the verified sources make.",
     {"vaccine": ("string", "Vaccine name, e.g. Influenza"),
      "products": ("array", "Product names to compare; leave out for all products of the vaccine")}),
    ("sl_reimbursement", "Copilot: official BAG Spezialitätenliste entry per product: public price CHF, pack, "
     "SL status, limitations (checked against the person if shared), validity dates, official link, release "
     "date. Give products, or a vaccine for all its products.",
     {"products": ("array", "Product names, e.g. ['Efluelda']; leave out to get every product of the vaccine"),
      "vaccine": ("string", "Vaccine name, for all its products")}),
]
COPILOT_NAMES = {name for name, _, _ in COPILOT_TOOLS}


def context_prompt(context):
    """What the conversation is about, so the pharmacist need not repeat it"""
    if not context or not (context.get("vaccine") or context.get("products")):
        return ""
    parts = []
    if context.get("vaccine"):
        parts.append(f"vaccine under discussion: {context['vaccine']}")
    if context.get("products"):
        parts.append(f"products discussed: {', '.join(context['products'])}")
    return ("Conversation context (" + "; ".join(parts) + "). Use it when the pharmacist says 'this vaccine', "
            "'them', 'all options', 'the differences' without naming them.")

# The answer when the model refers to a doctor without having looked anything up: no unsourced facts
DOCTOR = {
    "en": "**A doctor must be consulted.** This question needs a medical assessment that the pharmacy "
          "cannot give. Please refer the person to a doctor.",
    "de": "**Eine Ärztin oder ein Arzt muss beigezogen werden.** Diese Frage braucht eine medizinische "
          "Beurteilung, die die Apotheke nicht geben kann. Bitte verweisen Sie die Person an eine Ärztin oder "
          "einen Arzt.",
    "fr": "**Un médecin doit être consulté.** Cette question nécessite une évaluation médicale que la "
          "pharmacie ne peut pas faire. Veuillez adresser la personne à un médecin.",
    "it": "**È necessario consultare un medico.** Questa domanda richiede una valutazione medica che la "
          "farmacia non può fornire. Si prega di indirizzare la persona a un medico.",
}
ENDED = "This conversation has ended: a doctor must be consulted. Click “Clear” to ask a new question."

# An answer that opens with a referral (rule 9) ends the conversation even when the model forgot see_doctor.
# Only the first line counts: a rule question ("when is a doctor's order needed?") does not open like this.
REFERRAL = re.compile(
    r"doctor must be consulted|(?:must|should) (?:see|consult) a doctor|refer (?:\w+ )?to a doctor"
    r"|(?:Arzt|Ärztin)[^.\n]*?(?:konsultiert|beigezogen|hinzugezogen|aufgesucht)"
    r"|médecin doit être consulté|consulter un médecin"
    r"|consultare un medico|medico deve essere consultato", re.IGNORECASE)


def opens_with_referral(text):
    return bool(REFERRAL.search(text.strip().split("\n", 1)[0]))

# Personal details typed into a question. A question that contains any is never sent to the model:
# the page checks it before sending (it gets these patterns from /api/setup) and reply() checks it again.
# The patterns are written so that Python's re and JavaScript's RegExp (flag "u") read them the same way:
# no \b next to accented letters, no inline flags. (kind, pattern, ignore case)
_L = "A-Za-zÀ-ÖØ-öø-ÿ"                       # a letter, also with accent
_NL, _NR = f"(?<![{_L}])", f"(?![{_L}])"     # word start and end, also next to accented letters
_NAME = "[A-ZÀ-ÖØ-Þ][a-zß-öø-ÿ]+"            # a capitalised word
_MONTHS = ("january february march april may june july august september october november december "
           "januar jänner februar märz mai juni juli oktober dezember "
           "janvier février mars avril juin juillet août septembre octobre novembre décembre "
           "gennaio febbraio marzo aprile maggio giugno luglio agosto settembre ottobre dicembre").split()
_MONTH_ABBR = "jan feb mär mar apr jun jul aug sep sept okt oct nov dez dec janv févr fév avr juil déc " \
              "gen mag giu lug ago set ott dic".split()
_MONTH = f"(({'|'.join(_MONTHS)})|({'|'.join(_MONTH_ABBR)})\\.?){_NR}"         # a month, also abbreviated
_MONTH_FULL = f"({'|'.join(m for m in _MONTHS if m != 'may')}){_NR}"   # without a year: "dose 2 may be" is no date


def _either(word):
    """The word with a capital or a small first letter, for patterns that are case-sensitive"""
    return f"[{word[0].upper()}{word[0].lower()}]{word[1:]}"


_WHO = "|".join(_either(w) for w in ("patient", "patientin", "patiente", "paziente", "person", "woman", "man",
                                      "lady", "child", "son", "daughter", "customer", "client", "cliente",
                                      "kunde", "kundin", "she", "he", "sie", "er", "elle", "il", "lei", "lui"))
_OWNER = "|".join(_either(w) for w in ("my", "his", "her", "their", "the patient's", "mein", "sein", "ihr",
                                        "son", "il suo", "la sua"))
PRIVACY = [
    # Date of birth and other dates, in any common format
    ("birth_date", r"(?<!\d)\d{1,2}\s?[./]\s?\d{1,2}\s?[./]\s?\d{2,4}(?!\d)", False),          # 3.4.1954, 3/4/54
    ("birth_date", r"(?<!\d)\d{1,2}\s?-\s?\d{1,2}\s?-\s?(19|20)\d\d(?!\d)", False),            # 03-04-1954
    ("birth_date", r"(?<![\d.])\d{1,2}\s\d{1,2}\s(19|20)\d\d(?!\d)", False),                  # 03 04 1954
    ("birth_date", r"(?<!\d)(19|20)\d\d\s?[./-]\s?\d{1,2}\s?[./-]\s?\d{1,2}(?!\d)", False),   # 1954-04-03
    ("birth_date", r"(?<![\d.])(0?[1-9]|1[0-2])\s?[./-]\s?(19|20)\d\d(?!\d)", False),         # 04/1954
    ("birth_date", r"(?<!\d)(0[1-9]|[12]\d|3[01])(0[1-9]|1[0-2])((19|20)\d\d|\d\d)(?!\d)", False),   # 03041954
    ("birth_date", r"(?<!\d)(19|20)\d\d(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)", False),   # 19540403
    ("birth_date", r"(?<![\w*])\*\s?(19|20)\d\d(?!\d)", False),                               # *1954
    ("birth_date", f"(?<!\\d)\\d{{1,2}}(\\.|st|nd|rd|th|er)?\\s*(of\\s+)?{_MONTH}\\s+(19|20)?\\d\\d(?!\\d)", True),
    ("birth_date", f"{_NL}{_MONTH}\\s+\\d{{1,2}}(st|nd|rd|th)?,?\\s+(19|20)\\d\\d(?!\\d)", True),   # April 3, 1954
    ("birth_date", f"{_NL}{_MONTH}\\s+(19|20)\\d\\d(?!\\d)", True),                                 # April 1954
    ("birth_date", f"(?<!\\d)\\d{{1,2}}(\\.|st|nd|rd|th|er)?\\s*(of\\s+)?{_MONTH_FULL}{_NR}", True),  # 3. April
    ("birth_date", f"{_NL}{_MONTH_FULL}\\s+\\d{{1,2}}(st|nd|rd|th|,){_NR}", True),                  # April 3rd
    # A label with a value ("DOB: ..."); "until the 20th birthday" or "if the date of birth is unknown" is a rule
    ("birth_date", f"{_NL}(date\\s+of\\s+birth|birth\\s?date|year\\s+of\\s+birth|d\\.?o\\.?b\\.?|"
                   "geburtsdatum|geburtsjahr|geb\\.|date\\s+de\\s+naissance|année\\s+de\\s+naissance|"
                   "data\\s+di\\s+nascita|anno\\s+di\\s+nascita)\\s*[:=]", True),
    ("birth_date", f"{_NL}(jahrgang|jg\\.?)\\s*'?\\d", True),
    ("birth_date", f"{_NL}((was|is|am|were)\\s+born|born\\s+(on|in)?\\s*'?\\d|geboren\\s+(am|im)?\\s*'?\\d|geb\\.\\s*\\d|"
                   "née?\\s+(le|en)|nat[oa]\\s+(il|nel)\\s)", True),
    # Age
    ("age", f"(?<!\\d)\\d{{1,3}}\\s?-?\\s?(years?|yrs?)[\\s-]+old{_NR}", True),
    ("age", f"(?<!\\d)\\d{{1,3}}\\s?(y/o|yo|j/o){_NR}", True),
    ("age", f"(?<!\\d)\\d{{1,3}}\\s?jahre?\\s+alt{_NR}", True),
    ("age", r"(?<!\d)\d{1,3}\s?-?\s?jährig", True),
    ("age", f"(?<!y ){_NL}(a|âgée?\\s+de)\\s+\\d{{1,3}}\\s+ans{_NR}", True),   # not "il y a 2 ans" (ago)
    ("age", f"{_NL}(ha|età\\s+di)\\s+\\d{{1,3}}\\s+anni{_NR}", True),          # not "meno di 16 anni"
    # Name: after a title (not "eine Frau", "die schwangere Frau") or when the text says what the person is called
    ("name", f"(?<![a-zäöü]e )(?<![Dd]er )(?<![Dd]en )(?<![Dd]em )(?<![Ee]iner )(?<![Ee]inem )(?<![Ee]inen )"
             f"{_NL}(Mr|Mrs|Ms|Miss|Mme|Mlle|Monsieur|Madame|Signora|Signor|Sig\\.ra|Sig|Herrn?|Frau|Hr|Fr)\\.?"
             f"\\s+{_NAME}", False),
    ("name", f"(^\\s*({_either('name')}|{_either('nom')}|{_either('nome')})\\s*:|{_NL}({_OWNER})\\s+"
             f"({_either('name')}|{_either('nom')}|{_either('nome')})\\s*(is|ist|est|è|:)?|{_NL}{_either('namens')}|"
             f"{_NL}({_WHO})\\s+(is\\s+)?(called|named|hei(ss|ß)t|s'appelle|si\\s+chiama))\\s+{_NAME}", False),
    # Address
    ("address", f"{_NL}[{_L}-]*(strasse|straße|str\\.|gasse|weg|platz|allee)\\s*\\d{{1,4}}[a-z]?{_NR}", True),
    ("address", f"{_NL}(rue|avenue|av\\.|chemin|boulevard|bd|via|viale|piazza|corso|vicolo)\\s+"
                f"(de\\s+la\\s+|de\\s+l'|du\\s+|des\\s+|de\\s+|d'|dei\\s+|del\\s+|della\\s+)?"
                f"[{_L}'-]+(\\s+[{_L}'-]+)?\\s*,?\\s*\\d{{1,4}}(?!\\d)", True),
    ("address", f"(?<!\\d)\\d{{1,4}}\\s+[{_L}]+\\s+(street|st\\.|road|rd\\.|avenue|ave\\.?|lane|drive){_NR}", True),
    # Postcode and place: "8001 Zürich", not "<1000 Neutrophile/µl"
    ("address", f"(?<![\\d.'<>≤≥=/])(CH-?)?(?!(19|20)\\d\\d)[1-9]\\d{{3}}\\s+{_NAME}(\\s+{_NAME})?"
                f"(?=\\s*([,.;:?!)]|$))", False),
    ("address", f"{_NL}(address|adresse|indirizzo)\\s*[:=]", True),
    ("address", f"{_NL}(wohnhaft|domicilié|domiciliato|lives\\s+at|wohnt\\s+(an|am|in\\s+der)){_NR}", True),
    # Sex
    ("sex", f"{_NL}(male|female|männlich|weiblich|masculine?|féminine?|feminine|maschio|femmina|maschile|"
            f"femminile){_NR}", True),
    ("sex", f"{_NL}(sex|gender|geschlecht|sexe|sesso)\\s*[:=]", True),
    # AHV number, e-mail, phone
    ("id", r"(?<!\d)756[.\s]?\d{4}[.\s]?\d{4}[.\s]?\d{2}(?!\d)", False),
    ("contact", r"[\w.+-]+@[\w-]+\.[\w.]+", False),
    ("contact", r"(\+41|(?<!\d)0)\s?\d{2}\s?\d{3}\s?\d{2}\s?\d{2}(?!\d)", False),
]
_PRIVACY = [(kind, re.compile(pattern, re.IGNORECASE if ignore_case else 0))
            for kind, pattern, ignore_case in PRIVACY]


# First names and surnames: one written like a name (Anna, ANNA), also without a title, counts as a name
NAMES = sorted({word for line in (Path(__file__).resolve().parent.parent / "Data" / "Person_names.txt")
                .read_text(encoding="utf-8").splitlines() if not line.startswith("#") for word in line.split()})
_NAMES = frozenset(NAMES)


# A word ("Jean-Pierre" is two), not after a saint's title: "fuoco di Sant'Antonio" is shingles
_WORD = re.compile(r"(?<!Sant')(?<!Sant’)(?<!San )(?<!Santa )(?<!Saint-)(?<!Sainte-)(?<!St\. )(?<!Sankt )"
                   r"(?<![^\W\d_])[^\W\d_]+")


def name_in(text):
    """The first word of the text that is a known first name or surname, written with a capital"""
    for word in _WORD.findall(text or ""):
        if word in _NAMES or (len(word) > 2 and word.isupper() and word.capitalize() in _NAMES):
            return word
    return None


def personal_in(text):
    """The kinds of personal details in the text (e.g. ["birth_date", "name"]), empty if there are none"""
    found = []
    for kind, pattern in _PRIVACY:
        if kind not in found and pattern.search(text or ""):
            found.append(kind)
    if "name" not in found and name_in(text):
        found.append("name")
    return found


# The answer when a question with personal details reaches the server anyway: it is not sent to the model
BLOCKED = {
    "en": "**Not sent: your question contains personal details** (such as a name, date of birth, age, address "
          "or sex). Please ask in general terms, e.g. “from 65: …”. To check the person entered in the form, "
          "tick the box below: their details are then replaced by placeholders.",
    "de": "**Nicht gesendet: Ihre Frage enthält persönliche Angaben** (z. B. Name, Geburtsdatum, Alter, Adresse "
          "oder Geschlecht). Bitte fragen Sie allgemein, z. B. «ab 65: …». Um die Person im Formular zu prüfen, "
          "setzen Sie das Häkchen unten: Ihre Angaben werden dann durch Platzhalter ersetzt.",
    "fr": "**Non envoyé : votre question contient des données personnelles** (p. ex. nom, date de naissance, âge, "
          "adresse ou sexe). Veuillez poser la question de manière générale, p. ex. « dès 65 ans : … ». Pour "
          "vérifier la personne du formulaire, cochez la case ci-dessous : ses données sont alors remplacées "
          "par des marqueurs.",
    "it": "**Non inviato: la sua domanda contiene dati personali** (ad es. nome, data di nascita, età, indirizzo "
          "o sesso). La preghiamo di porre la domanda in modo generale, ad es. «dai 65 anni: …». Per verificare "
          "la persona del modulo, spunti la casella qui sotto: i suoi dati vengono allora sostituiti da "
          "segnaposto.",
}


# A request to save personal information is refused without asking the model: the text is never sent
STORAGE = {
    "en": "**I'm sorry, I can't save personal information.** I don't store or remember anything about "
          "patients: the conversation is deleted when it is cleared. Please keep the patient's health "
          "information private and record it only in your pharmacy's own patient file.",
    "de": "**Entschuldigung, ich kann keine persönlichen Angaben speichern.** Ich speichere und merke mir "
          "nichts über Patientinnen und Patienten: Das Gespräch wird gelöscht, wenn es geleert wird. Bitte "
          "behandeln Sie die Gesundheitsdaten der Person vertraulich und halten Sie sie nur im "
          "Patientendossier Ihrer Apotheke fest.",
    "fr": "**Désolé, je ne peux pas enregistrer de données personnelles.** Je n'enregistre et ne retiens rien "
          "sur les patients : la conversation est effacée lorsqu'elle est vidée. Veuillez garder "
          "confidentielles les données de santé de la personne et ne les consigner que dans le dossier "
          "patient de votre pharmacie.",
    "it": "**Mi dispiace, non posso salvare dati personali.** Non salvo né ricordo nulla sui pazienti: la "
          "conversazione viene cancellata quando viene svuotata. La preghiamo di mantenere riservati i dati "
          "sanitari della persona e di registrarli solo nella cartella paziente della sua farmacia.",
}
STORE_REQUEST = re.compile("|".join((
    # English
    r"\b(can|could|would|will)\s+you\s+(please\s+)?(save|store|remember|memori[sz]e|keep|record|note\s+down)\b"
    r"(?!\s+(which|what|when|how|if|whether|who|where|why)\b)",
    r"^\s*(please\s+)?(save|store|remember|memori[sz]e|note\s+down|keep\s+track\s+of)\b",
    r"\b(save|store|remember|keep)\b[^.?!]{0,60}\b(for\s+(next\s+time|later|the\s+next\s+visit|the\s+future)"
    r"|in\s+(your|the)\s+(memory|system|database))",
    # German
    r"\b(kannst|könntest|können|könnten)\s+(du|sie)\s+([\wäöü]+\s+){0,3}(speichern|merken|notieren|festhalten)\b",
    r"^\s*(bitte\s+)?(speicher[en]?|merk\s+dir|merken\s+sie|notier[en]?)\b",
    # French
    r"\b(pouvez|peux|pourriez|pourrais)[- ](vous|tu)\s+([\wéèà']+\s+){0,3}"
    r"(enregistrer|mémoriser|retenir|sauvegarder|garder\s+en\s+mémoire)\b",
    r"^\s*(merci\s+d[e']\s*|veuillez\s+)?(enregistre[rz]?|mémorise[rz]?|retiens|sauvegarde[rz]?)\b",
    # Italian
    r"\b(puoi|potresti|può|potrebbe)\s+([\wàèéìòù']+\s+){0,3}(salvare|memorizzare|ricordare|registrare)\b",
    r"^\s*(per\s+favore\s+)?(salva|memorizza|ricordati|registra)\b",
)), re.IGNORECASE)


def storage_request(text):
    return bool(STORE_REQUEST.search(text or ""))


# --- Tools: each one calls the database (Core/QueryDatabase.py) or the rule engine (Core/VaccineTree.py)

def rows(result):
    return [dict(row) for row in result]


def names(sql):
    return [row[0] for row in db.query(sql)]


def find(value, known, what):
    """The exact name from the database. A small difference in case or spelling is accepted"""
    text = str(value or "").strip().casefold()
    for name in known:
        if name.casefold() == text:
            return name
    close = [name for name in known if text and (name.casefold().startswith(text) or text in name.casefold())]
    if len(close) == 1:
        return close[0]
    raise ValueError(f"Unknown {what} {value!r}. Known: {known}")


def vaccine_name(value):
    return find(value, names("SELECT name FROM vaccines ORDER BY id"), "vaccine")


def canton_code(value):
    cantons = rows(db.query("SELECT code, name FROM cantons ORDER BY code"))
    text = str(value or "").strip().casefold()
    for canton in cantons:
        if text in (canton["code"].casefold(), canton["name"].casefold()):
            return canton["code"]
    raise ValueError(f"Unknown canton {value!r}. Known codes: {[c['code'] for c in cantons]}")


def component_name(value):
    return find(value, names("SELECT DISTINCT component FROM schedule_rules ORDER BY component"), "component")


def reference_lists():
    return {
        "cantons": rows(db.query("SELECT code, name FROM cantons ORDER BY code")),
        "vaccines": names("SELECT name FROM vaccines ORDER BY id"),
        "components_by_vaccine": {
            vaccine: names_for(vaccine) for vaccine in names("SELECT name FROM vaccines ORDER BY id")},
        "risk_groups": names("SELECT DISTINCT risk_group FROM schedule_rules WHERE risk_group IS NOT NULL "
                             "ORDER BY risk_group"),
        "allergy_codes": {row["code"]: row["name_en"] for row in db.ingredients()},
    }


def names_for(vaccine):
    return [row[0] for row in db.query(
        """SELECT DISTINCT r.component FROM schedule_rules r JOIN vaccines v ON v.id = r.vaccine_id
           WHERE v.name = ? ORDER BY r.component""", (vaccine,))]


def pharmacy_rules(canton, vaccine=None):
    code = canton_code(canton)
    if vaccine:
        info = db.vaccine_in_canton(code, vaccine_name(vaccine))
        if info is None:
            return {"found": False, "note": "The database has no rule for this vaccine in this canton"}
        for key in ("klv_rules", "schedule_rules", "doctor_order_rules"):   # own tools
            info.pop(key, None)
        return info
    return {"vaccines": rows(db.rules_for_canton(code)), "conditions": rows(db.conditions_for_canton(code))}


def vaccine_in_all_cantons(vaccine):
    return rows(db.rules_for_vaccine(vaccine_name(vaccine)))


def insurance_coverage(vaccine):
    return rows(db.coverage_for_vaccine(vaccine_name(vaccine)))


def schedule_rules(vaccine):
    return rows(db.schedule_for_vaccine(vaccine_name(vaccine)))


def doctor_order_rules():
    return rows(db.doctor_order_rules())


def coadministration_rules():
    return rows(db.coadministration_rules())


def products(component):
    return db.products_for_component(component_name(component))


def vaccine_information(vaccine, language="en"):
    meta = load_meta()
    known = meta["vaccines"]
    key = str(vaccine).strip().casefold()
    if key not in known:
        matches = [k for k, v in known.items()
                   if any(key and key in str(n).casefold() for n in v.get("name", {}).values())]
        if len(matches) != 1:
            raise ValueError(f"Unknown vaccine {vaccine!r}. Known keys: {list(known)}")
        key = matches[0]
    lang = language if language in LANGUAGES else "en"
    entry = known[key]
    return {"vaccine": key, **{field: entry[field].get(lang) for field in entry
                               if isinstance(entry[field], dict) and lang in entry[field]},
            "source": {**meta["_source"], "title": meta["_source"].get("doc"), "version": meta.get("_checked")}}


ANSWER_KEYS = ("vaccine", "component", "status", "due", "next_dose_date", "reason", "pharmacy_allowed",
               "doctor_reasons", "other_cantons", "questions", "notes", "conflicts", "given_today",
               "insurance_status", "insurance_from", "insurance_until", "where_to_check")


def short_check(result):
    """The rule engine's answer without the parts the model does not need"""
    answers = []
    for answer in result["answers"]:
        item = {key: answer[key] for key in ANSWER_KEYS}
        item["products"] = [{"names": p["names"], "vaccine_type": p["vaccine_type"],
                             "suitable_with_allergies": p["suitable"], "allergens": p["allergens"]}
                            for p in answer["products"]]
        item["sources"] = [{k: s.get(k) for k in ("title", "version", "url", "page", "passage", "summary")}
                           for s in answer["sources"]]
        answers.append(item)
    return {"reference_date": result["reference_date"], "open_questions": result["questions"],
            "answers": answers, "same_visit": result["together"]}


def birth_date_for(age, today=None):
    """A birth date that gives this age today (the day after the birthday a year later)"""
    today = today or date.today()
    age = int(age)
    try:
        last = today.replace(year=today.year - age - 1)
    except ValueError:   # 29 February
        last = today.replace(year=today.year - age - 1, day=28)
    return date.fromordinal(last.toordinal() + 1)


TOOLS = [
    ("reference_lists", "Canton codes, vaccine names, components per vaccine, risk group names and allergy "
     "codes as the other tools need them.", {}),
    ("pharmacy_rules", "Cantonal rules: may a pharmacy in this canton vaccinate, is a prescription needed, "
     "minimum age, the canton's general conditions. Without vaccine: all vaccines of the canton.",
     {"canton": ("string", "Canton code, e.g. ZH"), "vaccine": ("string", "Vaccine name, optional")}),
    ("vaccine_in_all_cantons", "The pharmacy rule for one vaccine in every canton.",
     {"vaccine": ("string", "Vaccine name")}),
    ("insurance_coverage", "Federal insurance coverage rules (KLV Art. 12a, from 1 January 2027): who gets "
     "this vaccine paid by basic health insurance.", {"vaccine": ("string", "Vaccine name")}),
    ("schedule_rules", "Swiss vaccination plan rules (BAG): who should be vaccinated, doses, intervals, "
     "boosters, catch-up, risk groups.", {"vaccine": ("string", "Vaccine name")}),
    ("doctor_order_rules", "When a doctor's order is needed in every canton (e.g. pregnancy, "
     "immunodeficiency).", {}),
    ("coadministration_rules", "Rules on giving several vaccines at the same visit.", {}),
    ("products", "Vaccine products for a component, with manufacturer, type (live, inactivated, mRNA) and "
     "ingredients (for allergies).", {"component": ("string", "Component, e.g. Influenza or Pertussis")}),
    ("vaccine_information", "Patient information about a vaccination: what the disease is, its possible "
     "consequences, side effects (checked against Infovac).",
     {"vaccine": ("string", "Key, e.g. influenza, covid19, tbe, shingles, dt, pertussis, pneumococcal, "
                            "polio, menacwy, menb, rsv"),
      "language": ("string", "de, fr, it or en")}),
    ("check_person", "Run the rule engine for a person: for each vaccine whether it is due, the next dose "
     "date, whether the pharmacy may give it, insurance, open questions. The same check as the form.",
     {"canton": ("string", "Canton code of the pharmacy"),
      "birth_date": ("string", "YYYY-MM-DD. Leave out if only the age is known"),
      "age": ("integer", "Age in years, only if the birth date is not known"),
      "vaccines": ("array", "Vaccine names to check; leave out for all"),
      "groups": ("object", "Risk group name -> true/false, only for what is known"),
      "has_record": ("boolean", "true if the vaccination record was seen; then a vaccine missing from "
                                "doses was not given"),
      "doses": ("array", "Earlier doses: {type: dose type name, e.g. Influenza or "
                         "'Diphtheria-tetanus-pertussis (dTpa)', date: YYYY-MM-DD or null, product: optional}"),
      "allergies": ("array", "Allergy codes from reference_lists")}),
]
CURRENT_TOOL = ("check_current_person", "Run the rule engine for the person currently entered in the form. "
                "Optionally only for some vaccines.", {"vaccines": ("array", "Vaccine names; leave out for all")})
ANSWER_TOOL = ("answer", "Give the final answer to the pharmacist. Call it once, last.",
               {"text": ("string", "The answer in Markdown: **bold** for the key point, short '- ' lists"),
                "medical": ("boolean", "true if the answer contains any medical or legal content"),
                "contraindication": ("boolean", "true if the answer says a vaccine or product must not be given"),
                "see_doctor": ("boolean", "true if the person must be seen by a doctor; ends the conversation"),
                "storage_request": ("boolean", "true if you were asked to save or remember personal information")})
ANSWER_REQUIRED = ("text", "medical")


def schema(name, description, params):
    properties = {}
    for key, (kind, text) in params.items():
        properties[key] = {"type": kind, "description": text}
        if kind == "array":
            properties[key]["items"] = {"type": "object"} if key == "doses" else {"type": "string"}
    required = [key for key in params if (name == "answer" and key in ANSWER_REQUIRED)
                or (name == "check_person" and key == "canton")
                or (name in ("assess_vaccination", "compare_vaccine_products") and key == "vaccine")]
    return {"type": "function", "function": {"name": name, "description": description, "parameters": {
        "type": "object", "properties": properties, "required": required}}}


def sources_in(value, found):
    """Every source (title and version) in a tool result, for the page to show"""
    if isinstance(value, dict):
        # Prefixes as in QueryDatabase: source_title, rule_source_title, canton_source_title, title
        for key in [k for k in value if k.endswith("title") or k == "doc"]:
            prefix = key[:-len("title")] if key.endswith("title") else ""
            title = value[key]
            version = value.get(f"{prefix}version") or value.get(f"{prefix}date")
            if not isinstance(title, str) or version is None or not (prefix in ("", "source_")
                                                                     or prefix.endswith("source_")):
                continue
            entry = {"title": title, "version": str(version), "url": value.get(f"{prefix}url")}
            if entry not in found:
                found.append(entry)
        for item in value.values():
            sources_in(item, found)
    elif isinstance(value, list):
        for item in value:
            sources_in(item, found)
    return found


def partial_text(arguments):
    """The "text" value of the answer tool's arguments, which may still be incomplete JSON"""
    # Group 1: the string as far as it is complete, an escape cut in half is left out
    match = re.search(r'"text"\s*:\s*"((?:[^"\\]|\\u[0-9a-fA-F]{4}|\\[^u])*)', arguments)
    if not match:
        return ""
    try:
        text = json.loads(f'"{match.group(1)}"', strict=False)
    except json.JSONDecodeError:
        return ""
    return re.sub(r"[\ud800-\udfff]", "", text)   # half of an emoji


def read_stream(lines, on_text):
    """Puts a streamed reply (server-sent events) together to one message.
    on_text gets the answer so far whenever it grows"""
    content, calls, shown, received = "", {}, "", False
    for line in lines:
        line = line.decode("utf-8").strip()
        if not line.startswith("data:"):
            continue
        data = line[len("data:"):].strip()
        if data == "[DONE]":
            break
        event = json.loads(data)
        if event.get("error"):
            raise ValueError(f"The language model API answered with an error: {str(event['error'])[:300]}")
        if not event.get("choices"):
            continue
        received = True
        delta = event["choices"][0].get("delta") or {}
        content += delta.get("content") or ""
        if delta.get("content") and not calls and content.strip():   # a plain text answer
            shown = content
            on_text(content)
        for part in delta.get("tool_calls") or []:
            call = calls.setdefault(part.get("index", 0),
                                    {"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
            call["id"] = part.get("id") or call["id"]
            function = part.get("function") or {}
            call["function"]["name"] = function.get("name") or call["function"]["name"]
            call["function"]["arguments"] += function.get("arguments") or ""
            if call["function"]["name"] == "answer":
                text = partial_text(call["function"]["arguments"])
                if text and text != shown:
                    shown = text
                    on_text(text)
    if not received:
        raise ValueError("The language model API sent an empty answer")
    return {"content": content or None, "tool_calls": [calls[index] for index in sorted(calls)]}


def post(messages, tools, on_text=None):
    """One model reply. With on_text the reply is streamed"""
    body = {"model": MODEL, "messages": messages, "tools": tools, "temperature": 0}
    if on_text:
        body["stream"] = True
    headers = {"Content-Type": "application/json"}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    request = urllib.request.Request(f"{BASE_URL}/chat/completions", json.dumps(body).encode(), headers)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            if on_text and response.headers.get_content_type() == "text/event-stream":
                return read_stream(response, on_text)
            return json.load(response)["choices"][0]["message"]
    except urllib.error.HTTPError as error:
        raise ValueError(f"The language model API answered {error.code}: "
                         f"{error.read().decode(errors='replace')[:300]}") from error
    except (OSError, http.client.HTTPException) as error:   # URLError and TimeoutError are OSErrors
        raise ValueError(f"No connection to the language model API at {BASE_URL}") from error


class Assistant:
    """check: the form's check (server.check), so a person is checked exactly as in the form"""

    def __init__(self, check, dose_types, send=post):
        self.check, self.dose_types, self.send = check, dose_types, send

    def check_person(self, canton, birth_date=None, age=None, vaccines=None, groups=None, has_record=False,
                     doses=None, allergies=None):
        if not birth_date and age is None:
            raise ValueError("Give birth_date or age")
        doses = doses or []
        if isinstance(groups, list):   # aliases of single risk groups, each {group: true/false}
            groups = {key: value for group in groups if isinstance(group, dict) for key, value in group.items()}
        for dose in doses:
            dose["type"] = find(dose.get("type"), list(self.dose_types), "dose type")
        result = self.check({
            "canton": canton_code(canton),
            "birth_date": birth_date or birth_date_for(age).isoformat(),
            "vaccines": [vaccine_name(v) for v in vaccines or []],
            "groups": groups or {}, "has_record": bool(has_record or doses),
            "doses": [{"type": d["type"], "date": d.get("date"), "product": d.get("product")} for d in doses],
            "allergies": allergies,
        })
        answer = short_check(result)
        if not birth_date:
            answer["assumed_birth_date"] = "Only the age was given: checked with a birth date that gives this age"
        return answer

    def run(self, name, arguments, person, aliases=None):
        """aliases: the shared person's Aliases. The arguments may name them, and what the tools say
        about the person comes back with aliases in place of the personal values"""
        functions = {f.__name__: f for f in (
            reference_lists, pharmacy_rules, vaccine_in_all_cantons, insurance_coverage, schedule_rules,
            doctor_order_rules, coadministration_rules, products, vaccine_information)}
        if aliases:
            arguments = aliases.resolve(arguments)
        if name == "check_person":
            result = self.check_person(**arguments)
            return aliases.hide_check(result) if aliases else result
        if name == "check_current_person" and person:
            vaccines = arguments.get("vaccines")
            result = short_check(self.check({**person, "vaccines": [vaccine_name(v) for v in vaccines]
                                             if vaccines else person.get("vaccines") or []}))
            return aliases.hide_check(result) if aliases else result
        if name in functions:
            return functions[name](**arguments)
        raise ValueError(f"Unknown tool {name}")

    def copilot(self, name, arguments, person, aliases=None):
        """A Copilot tool: (what the model sees, cards for the page, context). The cards are built from the
        tool result itself, with the person's real values, and never pass through the model"""
        if aliases:
            arguments = aliases.resolve(arguments)
        vaccine = vaccine_name(arguments["vaccine"]) if arguments.get("vaccine") else None
        products = [str(p) for p in arguments.get("products") or []] or None
        if name == "assess_vaccination":
            if not person:
                raise ValueError("No person shared: ask the pharmacist to tick \"Share this person's details\"")
            result = copilot.assess(person, vaccine, self.check)
            kind, listed = "assess", result["_compare"]["products"]
        elif name == "compare_vaccine_products":
            result = copilot.compare(person, vaccine, self.check, products=products)
            kind, listed = "compare", result["products"]
        else:
            if products and not vaccine:
                vaccine = copilot.resolve_products(products)[0]["vaccine"]
            result = copilot.reimbursement(person, products, vaccine, self.check)
            kind, listed = "reimbursement", result["products"]
        context = {"vaccine": vaccine, "products": [p["product"] for p in listed]}
        return copilot.hide(result, aliases), copilot.card(kind, result), context

    def reply(self, messages, language="en", person=None, on_text=None, on_event=None, context=None):
        """messages: [{"role": "user" or "assistant", "content": text}], the last one from the user.
        An assistant message with "ended": true (a referral to a doctor) ends the conversation.
        person: the form's /api/check data, or None if the pharmacist did not allow sharing it.
        on_text: called with the answer so far while the model writes it. The returned text is final.
        on_event: called with {"privacy": "shared"} before the question is sent with the form's person,
        and with {"status": tool name} before each tool runs.
        A question with personal details typed into it (personal_in) is not sent: the answer says so,
        with privacy "blocked" and forget true.
        Returns {"text", "medical", "contraindication", "ended", "privacy", "sources", "tools", "history"}.
        history: the answer as the model wrote it, with aliases in place of personal values: send this
        back as the assistant's message"""
        if any(m.get("ended") for m in messages if isinstance(m, dict)):
            raise ValueError(ENDED)
        on_event = on_event or (lambda event: None)
        aliases = Aliases(person, {row["code"]: row["name_en"] for row in db.ingredients()}) if person else None
        history = [{"role": m["role"], "content": str(m["content"])[:4000]} for m in messages[-HISTORY:]
                   if m.get("role") in ("user", "assistant") and m.get("content")]
        if not history or history[-1]["role"] != "user":
            raise ValueError("Ask a question")
        if storage_request(history[-1]["content"]):   # refused before anything is sent to the model
            return self.refuse_storage(language)
        # Personal details typed into the conversation are never sent: the page blocks them already
        if any(personal_in(m["content"]) for m in history if m["role"] == "user"):
            return self.result(BLOCKED.get(language, BLOCKED["en"]), False, [], [], privacy="blocked", forget=True)
        privacy = "shared" if aliases else None
        if privacy:
            on_event({"privacy": privacy})
        copilot_tools = [t for t in COPILOT_TOOLS if person or t[0] != "assess_vaccination"]
        tools = [schema(*tool) for tool in TOOLS + ([CURRENT_TOOL] if person else []) + copilot_tools
                 + [ANSWER_TOOL]]
        context = {"vaccine": (context or {}).get("vaccine"), "products": list((context or {}).get("products") or [])}
        conversation = [{"role": "system", "content": SYSTEM.format(
            today=date.today().isoformat(), language=LANGUAGES.get(language, "English"),
            person=aliases.prompt() if aliases else PERSON_OFF, context=context_prompt(context))}] + history
        used, sources, nudged, cards = [], [], False, []
        if on_text and aliases:
            shown, on_text = on_text, lambda text: shown(aliases.reveal(text, partial=True))

        for _ in range(MAX_ROUNDS):
            # Nothing is shown before a tool has returned: until then the answer may still be refused
            stream = (on_text,) if on_text and used else ()
            message = self.send(conversation, tools, *stream)
            calls = message.get("tool_calls") or []
            conversation.append({"role": "assistant", "content": message.get("content"),
                                 **({"tool_calls": calls} if calls else {})})
            if not calls:   # plain text instead of the answer tool
                if used:
                    return self.result(message.get("content") or "", True, sources, used, aliases,
                                       privacy=privacy, cards=cards, context=context)
                if nudged:
                    return self.result(NO_SOURCE, True, [], used, privacy=privacy)
                nudged = True
                conversation.append({"role": "user", "content": "Use the tools to look this up, then call answer."})
                continue
            for call in calls:
                name = call["function"]["name"]
                try:
                    arguments = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    arguments = None
                if name == "answer" and isinstance(arguments, dict):
                    if arguments.get("storage_request") is True:
                        return self.refuse_storage(language)
                    medical = arguments.get("medical", True) is not False
                    flags = {"contraindication": arguments.get("contraindication") is True,
                             "ended": arguments.get("see_doctor") is True, "privacy": privacy}
                    if flags["ended"] and not used:   # a referral needs no source, but gets no facts either
                        return self.result(DOCTOR.get(language, DOCTOR["en"]), True, [], used, **flags)
                    if medical and not used:   # the rule: no medical answer without a tool result
                        output = ("Refused: a medical answer needs tool results from this turn. Call the "
                                  "tools that contain the answer first. If none does, say the database "
                                  "does not contain it.")
                    else:
                        return self.result(str(arguments.get("text", "")), medical, sources, used, aliases,
                                           **flags, cards=cards, context=context)
                elif not isinstance(arguments, dict):
                    output = "Error: the arguments are not valid JSON"
                else:
                    on_event({"status": name})
                    try:
                        if name in COPILOT_NAMES:
                            value, more, found = self.copilot(name, arguments, person, aliases)
                            cards = [c for c in cards if c["type"] not in {m["type"] for m in more}] + more
                            # A follow-up about one product keeps the others: "all of them" still means all
                            same = found["vaccine"] in (None, context["vaccine"])
                            context = {"vaccine": found["vaccine"] or context["vaccine"],
                                       "products": list(dict.fromkeys((context["products"] if same else [])
                                                                      + found["products"]))}
                        else:
                            value = self.run(name, arguments, person, aliases)
                        used.append({"name": name, "arguments": arguments})
                        sources_in(value, sources)
                        output = json.dumps(value, default=str, ensure_ascii=False)
                        if len(output) > MAX_TOOL_TEXT:
                            output = output[:MAX_TOOL_TEXT] + " ... [cut: ask a narrower question]"
                    except (ValueError, KeyError, TypeError) as error:
                        output = f"Error: {aliases.hide_error(str(error)) if aliases else error}"
                conversation.append({"role": "tool", "tool_call_id": call["id"], "content": output})
        return self.result(NO_SOURCE if not used else "The question needed too many steps. Please ask "
                           "something narrower.", True, sources, used, privacy=privacy)

    @staticmethod
    def result(text, medical, sources, used, aliases=None, contraindication=False, ended=False, privacy=None,
               forget=False, cards=None, context=None):
        """cards: the Copilot's tool data for the page (copilot.card). context: {"vaccine", "products"} the
        page sends back with the next question; None leaves the page's context as it is"""
        text = text.strip() or NO_SOURCE
        ended = ended or (medical and opens_with_referral(text))
        return {"text": aliases.reveal(text) if aliases else text, "medical": medical,
                "contraindication": contraindication, "ended": ended, "privacy": privacy, "forget": forget,
                "sources": sources, "tools": [u["name"] for u in used], "history": text,
                "cards": cards or [], "context": context}

    @classmethod
    def refuse_storage(cls, language):
        """forget: the page drops the request from the conversation, so its details are not sent again"""
        return cls.result(STORAGE.get(language, STORAGE["en"]), False, [], [], forget=True)
