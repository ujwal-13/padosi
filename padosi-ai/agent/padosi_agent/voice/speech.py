"""Language detection from the transcript script/words, and amounts said naturally per language.

The LLM writes amounts as tokens <<amt:6461>>; render_amounts() turns them into words for TTS, so a spelled-out
number can never be invented by the model (the guard in brain.py checks the token values against tool data).
"""
from __future__ import annotations

import re

LANG_NAMES = {"en": "English", "hinglish": "Hinglish (Hindi in Latin script)", "hi": "Hindi (Devanagari)",
              "mr": "Marathi", "ta": "Tamil", "te": "Telugu", "bn": "Bengali", "gu": "Gujarati", "kn": "Kannada",
              "ml": "Malayalam", "pa": "Punjabi", "or": "Odia"}
# BCP-47 codes Sarvam/ElevenLabs use
LANG_BCP47 = {"en": "en-IN", "hinglish": "hi-IN", "hi": "hi-IN", "mr": "mr-IN", "ta": "ta-IN", "te": "te-IN",
              "bn": "bn-IN", "gu": "gu-IN", "kn": "kn-IN", "ml": "ml-IN", "pa": "pa-IN", "or": "od-IN"}

_SCRIPTS = [("hi", 0x0900, 0x097F), ("bn", 0x0980, 0x09FF), ("pa", 0x0A00, 0x0A7F), ("gu", 0x0A80, 0x0AFF),
            ("or", 0x0B00, 0x0B7F), ("ta", 0x0B80, 0x0BFF), ("te", 0x0C00, 0x0C7F), ("kn", 0x0C80, 0x0CFF),
            ("ml", 0x0D00, 0x0D7F)]
_MARATHI = re.compile(r"(आहे|माझ|मी |केला|केले|किती|आठवड्यात|नाव|झाला|झाले|दाखव|सांग|महिन्यात|आज मी)")
_HINGLISH = re.compile(r"\b(kitna|kitne|kya|kyaa|maine|mera|meri|mere|hai|hain|kharch|kharcha|hafte|hafta|mahine|"
                       r"aaj|kal|dikhao|batao|bata|paise|rupaye|kaha|kahan|kaun|wala|wali|pe|ko|tha|thi|hua|kiya)\b", re.I)


# Sarvam's auto language-ID sometimes writes Hindi speech in Gujarati/Bengali/Gurmukhi/Odia script. Those Unicode
# blocks follow the Devanagari layout (same offsets), so a block shift turns it back into readable Hindi.
_SHIFT_BLOCKS = [(0x0980, 0x09FF), (0x0A00, 0x0A7F), (0x0A80, 0x0AFF), (0x0B00, 0x0B7F)]
_WAKE = re.compile(r"^\s*(?:(?:hey|hi|ok|हे|है)\s*[,.]?\s*)?(?:pay\s*tm|paytm|pay\s*t\.?\s*m\.?|पेटीएम|पेटिएम|पे टी एम)\s*[,.!?।]*\s*", re.I)


def normalize_transcript(text: str) -> str:
    """Script fix-up + drop a leading wake word ("Paytm, ..." / "Hey Paytm ...")."""
    out = []
    for ch in text or "":
        o = ord(ch)
        for a, b in _SHIFT_BLOCKS:
            if a <= o <= b:
                ch = chr(0x0900 + (o - a))
                break
        out.append(ch)
    return _WAKE.sub("", "".join(out)).strip()


ALLOWED_LANGS = ("en", "hi", "hinglish")


def reply_lang(text: str) -> str:
    """The language we answer in: English, Hindi or Hinglish only (the phone's STT can mislabel Hindi)."""
    lang = detect_lang(text)
    if lang in ALLOWED_LANGS:
        return lang
    return "en" if lang == "en" else "hi"


def detect_lang(text: str) -> str:
    counts: dict[str, int] = {}
    for ch in text:
        o = ord(ch)
        for code, a, b in _SCRIPTS:
            if a <= o <= b:
                counts[code] = counts.get(code, 0) + 1
                break
    if counts:
        code = max(counts, key=counts.get)
        if code == "hi" and _MARATHI.search(text):
            return "mr"
        return code
    if len(_HINGLISH.findall(text)) >= 2 or (len(_HINGLISH.findall(text)) == 1 and len(text.split()) <= 4):
        return "hinglish"
    return "en"


# ---------------------------------------------------------------- English (Indian system)
_EN_ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen " \
           "seventeen eighteen nineteen".split()
_EN_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def _en_below_100(n: int) -> str:
    if n < 20:
        return _EN_ONES[n]
    t, o = divmod(n, 10)
    return _EN_TENS[t] + ("-" + _EN_ONES[o] if o else "")


def _en_below_1000(n: int) -> str:
    h, r = divmod(n, 100)
    parts = []
    if h:
        parts.append(_EN_ONES[h] + " hundred")
    if r:
        parts.append(("and " if h else "") + _en_below_100(r))
    return " ".join(parts) or "zero"


def en_words(n: int) -> str:
    if n == 0:
        return "zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append(en_words(crore) + " crore")
    if lakh:
        parts.append(_en_below_100(lakh) + " lakh")
    if thousand:
        parts.append(_en_below_100(thousand) + " thousand")
    if n:
        parts.append(_en_below_1000(n) if (n >= 100 or not parts) else "and " + _en_below_100(n))
    return " ".join(parts)


# ---------------------------------------------------------------- Hindi (0-99 are irregular words)
_HI_0_99 = (
    "शून्य एक दो तीन चार पाँच छह सात आठ नौ दस ग्यारह बारह तेरह चौदह पंद्रह सोलह सत्रह अठारह उन्नीस "
    "बीस इक्कीस बाईस तेईस चौबीस पच्चीस छब्बीस सत्ताईस अट्ठाईस उनतीस तीस इकतीस बत्तीस तैंतीस चौंतीस पैंतीस छत्तीस "
    "सैंतीस अड़तीस उनतालीस चालीस इकतालीस बयालीस तैंतालीस चवालीस पैंतालीस छियालीस सैंतालीस अड़तालीस उनचास पचास "
    "इक्यावन बावन तिरपन चौवन पचपन छप्पन सत्तावन अट्ठावन उनसठ साठ इकसठ बासठ तिरसठ चौंसठ पैंसठ छियासठ सड़सठ "
    "अड़सठ उनहत्तर सत्तर इकहत्तर बहत्तर तिहत्तर चौहत्तर पचहत्तर छिहत्तर सतहत्तर अठहत्तर उनासी अस्सी इक्यासी बयासी "
    "तिरासी चौरासी पचासी छियासी सत्तासी अट्ठासी नवासी नब्बे इक्यानबे बानबे तिरानबे चौरानबे पंचानबे छियानबे सत्तानबे "
    "अट्ठानबे निन्यानबे"
).split()
assert len(_HI_0_99) == 100


def hi_words(n: int) -> str:
    if n < 100:
        return _HI_0_99[n]
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    hundred, n = divmod(n, 100)
    if crore:
        parts.append(hi_words(crore) + " करोड़")
    if lakh:
        parts.append(_HI_0_99[lakh] + " लाख")
    if thousand:
        parts.append(_HI_0_99[thousand] + " हज़ार")
    if hundred:
        parts.append(_HI_0_99[hundred] + " सौ")
    if n:
        parts.append(_HI_0_99[n])
    return " ".join(parts)


_RUPEE = {"en": ("rupee", "rupees"), "hi": ("रुपया", "रुपये"), "hinglish": ("rupaya", "rupaye"), "mr": ("रुपया", "रुपये"),
          "ta": ("ரூபாய்", "ரூபாய்"), "te": ("రూపాయి", "రూపాయలు"), "bn": ("টাকা", "টাকা"), "gu": ("રૂપિયો", "રૂપિયા"),
          "kn": ("ರೂಪಾಯಿ", "ರೂಪಾಯಿ"), "ml": ("രൂപ", "രൂപ"), "pa": ("ਰੁਪਏ", "ਰੁਪਏ"), "or": ("ଟଙ୍କା", "ଟଙ୍କା")}


def say_amount(n: float | int, lang: str) -> str:
    n = int(round(float(n)))
    one, many = _RUPEE.get(lang, _RUPEE["en"])
    unit = one if n == 1 else many
    if lang == "en":
        return f"{en_words(n)} {unit}"
    if lang == "hi":
        return f"{hi_words(n)} {unit}"
    # other languages: Indian-grouped digits + the local word; Sarvam/ElevenLabs TTS read digits in that language
    return f"{_indian_group(n)} {unit}"


def _indian_group(n: int) -> str:
    s = str(n)
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    head = re.sub(r"(\d)(?=(\d{2})+$)", r"\1,", head)
    return f"{head},{tail}"


AMT_TOKEN = re.compile(r"<<\s*amt\s*:\s*([\d.,]+)\s*>>")
COUNT_TOKEN = re.compile(r"<<\s*n\s*:\s*(\d+)\s*>>")


def render_amounts(text: str, lang: str) -> str:
    text = AMT_TOKEN.sub(lambda m: say_amount(float(m.group(1).replace(",", "")), lang), text)
    text = COUNT_TOKEN.sub(lambda m: (en_words(int(m.group(1))) if lang == "en" else hi_words(int(m.group(1)))
                                      if lang == "hi" and int(m.group(1)) < 100 else m.group(1)), text)
    # stray "₹6,461" written by the model anyway -> words
    text = re.sub(r"₹\s?([\d,]+)", lambda m: say_amount(int(m.group(1).replace(",", "")), lang), text)
    return re.sub(r"\s{2,}", " ", text).strip()
