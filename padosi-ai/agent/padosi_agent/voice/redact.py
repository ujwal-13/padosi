"""PII redactor for voice transcripts. Runs BEFORE the LLM, the logs and the app's transcript stream.

Two layers:
  1. Rules with validation (Indian phone, UPI id, Aadhaar+Verhoeff, PAN, card+Luhn, bank account, IFSC, email,
     pincode, spoken digit strings in English/Hindi/Hinglish). Deterministic, ~0.1 ms.
  2. A Hugging Face token-classification model for person names (and street addresses), loaded once, CPU.
     Model id from VOICE_NER_MODEL (see voice/redaction_eval/RESULTS.md for the comparison). VOICE_NER_MODEL=off
     disables it (rules only).

redact(text) -> Redaction(text=..., entities=[(label, start, end)], counts={label: n}). The original text is
never stored or logged here.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger("padosi.voice.redact")

# ---------------------------------------------------------------- helpers
_DIGIT_MAP = {ord(c): str(i) for i, c in enumerate("०१२३४५६७८९")}
for _block in ("০১২৩৪৫৬৭৮৯", "૦૧૨૩૪૫૬૭૮૯", "௦௧௨௩௪௫௬௭௮௯", "౦౧౨౩౪౫౬౭౮౯", "೦೧೨೩೪೫೬೭೮೯", "൦൧൨൩൪൫൬൭൮൯", "੦੧੨੩੪੫੬੭੮੯"):
    _DIGIT_MAP.update({ord(c): str(i) for i, c in enumerate(_block)})


def _ascii_digits(s: str) -> str:
    """Indic digits -> ASCII, one char for one char (offsets stay valid)."""
    return s.translate(_DIGIT_MAP)


def luhn_ok(d: str) -> bool:
    tot, alt = 0, False
    for ch in reversed(d):
        n = int(ch)
        if alt:
            n = n * 2 - 9 if n > 4 else n * 2
        tot += n
        alt = not alt
    return tot % 10 == 0


_V_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5], [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
        [3, 4, 0, 1, 2, 8, 9, 5, 6, 7], [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
        [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3], [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
        [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_V_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4], [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
        [8, 9, 1, 6, 0, 4, 3, 5, 2, 7], [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
        [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_ok(d: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(d)):
        c = _V_D[c][_V_P[i % 8][int(ch)]]
    return c == 0


# ---------------------------------------------------------------- rules
_ACCOUNT_KW = re.compile(r"(account|a/?c\b|acct|khata|खाता|अकाउंट|ac no|bank)", re.I)
_AADHAAR_KW = re.compile(r"(aadha+r|adhar|आधार|uid)", re.I)
_PHONE_KW = re.compile(r"(phone|mobile|number|no\.?|call|whatsapp|नंबर|फोन|मोबाइल|नम्बर)", re.I)
_PIN_KW = re.compile(r"(pin ?code|pincode|पिन ?कोड|zip)", re.I)

EMAIL = re.compile(r"[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+")
UPI = re.compile(r"(?<![\w@])[\w.\-]{2,64}@(?:ok)?[a-zA-Z]{2,20}\b(?!\.\w)")
PAN = re.compile(r"\b[A-Za-z]{3}[PCHFATBLJGpchfatbljg][A-Za-z]\d{4}[A-Za-z]\b")
IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
# "14 Hill Road", "flat 302 Sai Krupa Society", "12 MG Marg": house number + up to 3 words + a street word
STREET = re.compile(r"\b(?:(?:flat|house|room|plot|shop)\s)?\d{1,4}[A-Za-z]?,?\s+(?:[\w.]+\s+){0,3}?"
                    r"(?:road|rd|marg|street|lane|nagar|chowk|society|apartments?|building|bldg|colony|galli|gali)\b", re.I)
# digit runs with single space/hyphen/dot separators, optional +91
NUMRUN = re.compile(r"(?<![\w])\+?\d(?:[\s\-.]?\d){5,22}(?![\w])")

# spoken digits (STT sometimes writes numbers as words): 7+ digit words in a row -> a number string
_DIGIT_WORDS = {
    # English
    "zero": 0, "oh": 0, "o": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "double": -2, "triple": -3,
    # Hinglish (roman Hindi)
    "shunya": 0, "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5, "panch": 5, "chhe": 6, "che": 6,
    "chah": 6, "saat": 7, "sat": 7, "aath": 8, "aat": 8, "nau": 9, "no": 9,
    # Hindi / Marathi (Devanagari)
    "शून्य": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छे": 6, "सात": 7,
    "आठ": 8, "नौ": 9, "नो": 9, "शुन्य": 0, "दोन": 2, "पाच": 5, "सहा": 6, "नऊ": 9,
}
_WORD = re.compile(r"[^\s,.;:!?।]+")


def _spoken_digit_spans(text: str) -> list[tuple[int, int, str]]:
    out, run = [], []  # run: list of (start, end, value)
    def flush():
        digits = 0
        for _, _, v in run:
            digits += 1 if v >= 0 else 0
        if digits >= 7:
            out.append((run[0][0], run[-1][1], "NUMBER"))
    for m in _WORD.finditer(text):
        w = m.group(0).lower()
        v = _DIGIT_WORDS.get(w)
        if v is None and w.isdigit() and len(w) <= 3:
            v = 1  # mixed "nine eight 2 0 0" counts too
        if v is None:
            flush()
            run = []
        else:
            run.append((m.start(), m.end(), v))
    flush()
    return out


def _classify_digits(raw: str, digits: str, ctx: str) -> str | None:
    n = len(digits)
    if n >= 13 and n <= 19 and luhn_ok(digits):
        return "CARD"
    if n == 12 and digits[0] not in "01" and (verhoeff_ok(digits) or _AADHAAR_KW.search(ctx)):
        return "AADHAAR"
    if n == 10 and digits[0] in "6789":
        return "PHONE"
    if n == 12 and digits.startswith("91") and digits[2] in "6789":
        return "PHONE"
    if n == 11 and digits.startswith("0") and digits[1] in "6789":
        return "PHONE"
    if 9 <= n <= 18 and _ACCOUNT_KW.search(ctx):
        return "ACCOUNT"
    if n == 6 and digits[0] != "0" and _PIN_KW.search(ctx):
        return "ADDRESS"
    if 8 <= n <= 9 and _PHONE_KW.search(ctx):
        return "PHONE"  # landline / partial number said with "number"
    if n >= 9:
        return "NUMBER"  # any other long id (amounts are never this long)
    return None


def rule_spans(text: str) -> list[tuple[int, int, str]]:
    t = _ascii_digits(text)
    spans: list[tuple[int, int, str]] = []
    taken = [False] * len(t)

    def add(s: int, e: int, label: str):
        if any(taken[s:e]):
            return
        spans.append((s, e, label))
        for i in range(s, e):
            taken[i] = True

    for m in EMAIL.finditer(t):
        add(m.start(), m.end(), "EMAIL")
    for m in UPI.finditer(t):
        add(m.start(), m.end(), "UPI_ID")
    for m in PAN.finditer(t):
        add(m.start(), m.end(), "PAN")
    for m in IFSC.finditer(t):
        add(m.start(), m.end(), "IFSC")
    for m in STREET.finditer(t):
        add(m.start(), m.end(), "ADDRESS")
    for m in NUMRUN.finditer(t):
        raw = m.group(0)
        digits = re.sub(r"\D", "", raw)
        ctx = t[max(0, m.start() - 40): m.start()]
        label = _classify_digits(raw, digits, ctx)
        if label:
            add(m.start(), m.end(), label)
    for s, e, label in _spoken_digit_spans(t):
        add(s, e, label)
    return spans


# ---------------------------------------------------------------- NER model
_NAME_LABELS = {"PER", "PERSON", "B-PER", "I-PER", "GIVENNAME", "SURNAME", "FIRSTNAME", "LASTNAME", "MIDDLENAME",
                "NAME", "USERNAME", "PREFIX_NAME", "I-GIVENNAME", "I-SURNAME", "FULLNAME", "NAME_STUDENT"}
_ADDR_LABELS = {"STREET", "STREETADDRESS", "BUILDINGNUM", "ZIPCODE", "SECONDARYADDRESS", "ADDRESS", "STREET_ADDRESS"}
_NUM_LABELS = {"TELEPHONENUM": "PHONE", "PHONE_NUM": "PHONE", "PHONENUMBER": "PHONE", "ACCOUNTNUM": "ACCOUNT",
               "CREDITCARDNUMBER": "CARD", "IDCARDNUM": "NUMBER", "TAXNUM": "PAN", "SOCIALNUM": "NUMBER",
               "DRIVERLICENSENUM": "NUMBER", "EMAIL": "EMAIL", "PASSWORD": "NUMBER", "ID_NUM": "NUMBER"}

_ner_lock = threading.Lock()
_ner_pipes: dict[str, object] = {}


def _norm_label(lbl: str) -> str | None:
    l = lbl.upper().replace("B-", "").replace("I-", "")
    if l in _NAME_LABELS or "NAME" in l and "USER" not in l:
        return "NAME"
    if l in _ADDR_LABELS:
        return "ADDRESS"
    return _NUM_LABELS.get(l)


def ner_pipe(model_id: str):
    with _ner_lock:
        if model_id not in _ner_pipes:
            from transformers import pipeline  # heavy import, only when the model is used
            t0 = time.time()
            _ner_pipes[model_id] = pipeline("token-classification", model=model_id, aggregation_strategy="simple",
                                            device=-1)
            log.info("NER model %s loaded in %.1fs", model_id, time.time() - t0)
        return _ner_pipes[model_id]


def ner_spans(text: str, model_id: str, min_score: float = 0.5) -> list[tuple[int, int, str]]:
    if not text.strip():
        return []
    out = []
    for ent in ner_pipe(model_id)(text):
        label = _norm_label(str(ent.get("entity_group") or ent.get("entity") or ""))
        if not label or float(ent.get("score", 0)) < min_score:
            continue
        s, e = int(ent["start"]), int(ent["end"])
        # grow to whole words (sub-word tokenizers cut Indic words)
        while s > 0 and not text[s - 1].isspace() and text[s - 1] not in ",.;:!?।\"'(":
            s -= 1
        while e < len(text) and not text[e].isspace() and text[e] not in ",.;:!?।\"')":
            e += 1
        if text[s:e].strip():
            out.append((s, e, label))
    return out


# ---------------------------------------------------------------- public API
DEFAULT_MODEL = os.getenv("VOICE_NER_MODEL", "Babelscape/wikineural-multilingual-ner")  # winner, see voice/redaction_eval/RESULTS.md
_ALWAYS_ALLOW = {"paytm", "padosi", "upi", "rupees", "rupee", "rs", "inr", "mumbai", "mulund", "bandra"}


@dataclass
class Redaction:
    text: str
    entities: list[tuple[str, int, int]] = field(default_factory=list)  # (label, start, end) in the ORIGINAL text
    ms: float = 0.0

    @property
    def counts(self) -> dict[str, int]:
        c: dict[str, int] = {}
        for label, _, _ in self.entities:
            c[label] = c.get(label, 0) + 1
        return c


def redact(text: str, allow: set[str] | None = None, model_id: str | None = None) -> Redaction:
    """Mask PII with typed placeholders. `allow` = lower-cased words/phrases never masked (e.g. shop names)."""
    t0 = time.perf_counter()
    if not text:
        return Redaction(text="")
    model_id = DEFAULT_MODEL if model_id is None else model_id
    spans = rule_spans(text)
    if model_id and model_id.lower() != "off":
        try:
            spans += ner_spans(text, model_id)
        except Exception as e:  # noqa: BLE001 - the model failing must never leak text; rules still applied
            log.warning("NER failed (%s); rules only", type(e).__name__)
    allow_l = {a.lower() for a in (allow or set())} | _ALWAYS_ALLOW
    keep = []
    for s, e, label in spans:
        frag = text[s:e].strip().lower()
        if label == "NAME" and (frag in allow_l or any(frag in a for a in allow_l if len(frag) > 3)):
            continue
        keep.append((s, e, label))
    # merge overlaps: rule spans (first) win over model spans
    keep.sort(key=lambda x: (x[0], -(x[1] - x[0])))
    merged: list[tuple[int, int, str]] = []
    for s, e, label in keep:
        if merged and s < merged[-1][1]:
            ps, pe, pl = merged[-1]
            merged[-1] = (ps, max(pe, e), pl)
            continue
        merged.append((s, e, label))
    out, last = [], 0
    for s, e, label in merged:
        out.append(text[last:s])
        out.append(f"[{label}]")
        last = e
    out.append(text[last:])
    red = re.sub(r"(\[(\w+)\])(\s*\[\2\])+", r"\1", "".join(out))  # "[NAME] [NAME]" -> "[NAME]"
    return Redaction(text=red, entities=[(l, s, e) for s, e, l in merged], ms=(time.perf_counter() - t0) * 1000)
