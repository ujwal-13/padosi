"""One voice turn: redact -> detect language -> Nemotron with tools over the customer's data -> spoken reply.

Rules (same as the rest of Padosi): the LLM never invents facts. Amounts come out as <<amt:N>> tokens and every N
must appear in the data we fetched (guard), else we answer from a deterministic template. Payment data is simulated.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import time

from .. import config, llm
from . import session as vs
from . import tools
from .env import voice_env
from .redact import redact
from .speech import AMT_TOKEN, LANG_NAMES, detect_lang, render_amounts, say_amount

log = logging.getLogger("padosi.voice")
LOG_TEXT = voice_env("VOICE_LOG_TEXT", "1") not in ("0", "false", "no")
LLM_TIMEOUT = float(voice_env("VOICE_LLM_TIMEOUT_S", "14"))
MAX_TOOL_ROUNDS = 2
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

SYSTEM = """You are Padosi, the voice assistant in the Padosi payments app (Paytm hackathon demo). You talk to ONE customer about THEIR OWN payments.
Today is {today} ({weekday}), time {now} IST. Weeks start on Monday.

Hard rules:
- First call the tool that answers the question (period/category/shop filters as the customer said them). Use ONLY numbers from tool results of this turn. Never guess, estimate or add up numbers yourself. If the tools cannot answer, say so briefly.
- Reply in {lang_name}, the language the customer just used{script_hint}. Keep it to 1-2 short spoken sentences. No lists, markdown, emoji or IDs.
- Write EVERY rupee amount (totals and single payments alike) as <<amt:NUMBER>> with the exact number from the data, e.g. "You spent <<amt:6461>> this week" or "<<amt:340>> at Casserts". Never write amounts as words or bare digits, never use ₹ or "Rs". Counts (number of payments) are plain digits.
- Say dates naturally (today, yesterday, on Tuesday). Shop names stay as they are.
- All payment data here is SIMULATED demo Paytm data. "All my payments" / "my account" means the customer's Paytm payments in this data. Never claim access to a real bank account; if asked, say you only see their (simulated) Paytm payments in Padosi.
- Text like [PHONE], [NAME], [UPI_ID] is personal data we removed for privacy. Never ask for personal details and never try to guess them.
- Off-topic requests: one friendly sentence saying you can help with their spending, recent payments, Padosi passes and where to go next.
- Spend totals count successful payments only."""

_SCRIPT_HINT = {"hi": " (Devanagari script)", "mr": " (Devanagari script)", "hinglish": " (Hindi words in Latin script, like the customer)",
                "ta": " (Tamil script)", "te": " (Telugu script)", "bn": " (Bengali script)", "gu": " (Gujarati script)",
                "kn": " (Kannada script)", "ml": " (Malayalam script)"}


def _numbers(obj, out: set[float]) -> set[float]:
    if isinstance(obj, bool):
        return out
    if isinstance(obj, (int, float)):
        out.add(round(float(obj), 2))
    elif isinstance(obj, dict):
        for v in obj.values():
            _numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _numbers(v, out)
    return out


def _clean(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S)
    text = re.sub(r"[*_#`|]+", "", text)
    # repair "<<amt:7586" / "<<amt:7586>" (the token must close so render + guard see it)
    text = re.sub(r"(<<\s*(?:amt|n)\s*:\s*[\d.,]*\d)(?:\s*>{1,2})?", r"\1>>", text)
    text = re.sub(r"(?<![<>])>(?!>)", "", text)
    return re.sub(r"\s+", " ", text).strip()


async def _pack(s: vs.VoiceSession) -> dict:
    hit = s.cache.get("pack")
    if hit and time.time() - hit[0] < 20:
        return hit[1]
    pack = await tools.context_pack(s.customer_id)
    s.cache["pack"] = (time.time(), pack)
    return pack


def _allow_words(pack: dict) -> set[str]:
    """Shop names from the customer's own data are not PII (keeps 'Casserts' from being masked as a name)."""
    words: set[str] = set()
    for key in ("spend_this_month", "spend_this_week"):
        for m in (pack.get(key) or {}).get("top_merchants") or []:
            words.add(str(m.get("name", "")).lower())
    for p in (pack.get("recent_payments") or {}).get("payments") or []:
        words.add(str(p.get("merchant_name", "")).lower())
    return {w for w in words if w}


# ---------------------------------------------------------------- deterministic fallback
_PERIOD_WORDS = [
    ("yesterday", r"yesterday|kal\b|कल|काल|நேற்று|నిన్న|গতকাল|ગઈકાલે|ನಿನ್ನೆ|ഇന്നലെ"),
    ("today", r"today|aaj|आज|இன்று|ఈరోజు|ఈ రోజు|আজ|આજે|ಇಂದು|ഇന്ന്"),
    ("last_week", r"last week|pichhle hafte|पिछले हफ्ते|पिछले सप्ताह|मागच्या आठवड्यात"),
    ("month", r"month|mahine|महीने|महिन्यात|மாத|నెల|মাস|મહિન|ತಿಂಗಳ|മാസ"),
    ("week", r"week|hafte|hafta|हफ्ते|सप्ताह|आठवड्यात|வாரம்|వారం|সপ্তাহ|અઠવાડિય|ವಾರ|ആഴ്ച"),
]
_RECENT = re.compile(r"recent|last (\d+ |few |five |three |)pay|latest|pichhle .*payment|aakhri|पिछले .*पेमेंट|आख़िरी|आखिरी|शेवटच", re.I)
_SPEND = re.compile(r"spen[dt]|kharch|खर्च|किती|செலவு|ఖర్చు|খরচ|ખર્ચ|ಖರ್ಚು|ചെലവ", re.I)
_PASS = re.compile(r"\bpass(es)?\b|पास", re.I)

_T = {
    "en": {"spend": "You spent {amt} across {n} payments {when}.", "none": "I don't see any payments {when}.",
           "top": " Most of it was at {shop}.", "recent": "Your last payment was {amt} at {shop}.",
           "passes": "You have {n} active Padosi passes.", "sorry": "Sorry, I couldn't get that right now. Please try again.",
           "when": {"today": "today", "yesterday": "yesterday", "week": "this week", "last_week": "last week", "month": "this month"}},
    "hi": {"spend": "आपने {when} {n} पेमेंट में {amt} खर्च किए।", "none": "{when} कोई पेमेंट नहीं दिखा।",
           "top": " सबसे ज़्यादा {shop} पर।", "recent": "आपका आख़िरी पेमेंट {shop} पर {amt} का था।",
           "passes": "आपके पास {n} चालू पडोसी पास हैं।", "sorry": "माफ़ कीजिए, अभी जवाब नहीं मिल पाया। फिर से पूछिए।",
           "when": {"today": "आज", "yesterday": "कल", "week": "इस हफ्ते", "last_week": "पिछले हफ्ते", "month": "इस महीने"}},
    "hinglish": {"spend": "Aapne {when} {n} payments mein {amt} kharch kiye.", "none": "{when} koi payment nahi dikha.",
                 "top": " Sabse zyada {shop} pe.", "recent": "Aapka last payment {shop} pe {amt} ka tha.",
                 "passes": "Aapke paas {n} active Padosi passes hain.", "sorry": "Sorry, abhi jawab nahi mil paaya. Phir se poochiye.",
                 "when": {"today": "aaj", "yesterday": "kal", "week": "is hafte", "last_week": "pichhle hafte", "month": "is mahine"}},
    "mr": {"spend": "तुम्ही {when} {n} पेमेंटमध्ये {amt} खर्च केले.", "none": "{when} एकही पेमेंट दिसले नाही.",
           "top": " सर्वात जास्त {shop} इथे.", "recent": "तुमचे शेवटचे पेमेंट {shop} इथे {amt} चे होते.",
           "passes": "तुमच्याकडे {n} चालू पडोसी पास आहेत.", "sorry": "माफ करा, आत्ता उत्तर मिळाले नाही. पुन्हा विचारा.",
           "when": {"today": "आज", "yesterday": "काल", "week": "या आठवड्यात", "last_week": "मागच्या आठवड्यात", "month": "या महिन्यात"}},
}
# spend-only templates for the other languages (recent/passes fall back to English there)
for _code, _spend, _none, _when in [
    ("ta", "{when} {n} பேமெண்ட்களில் {amt} செலவு செய்தீர்கள்.", "{when} பேமெண்ட் எதுவும் இல்லை.",
     {"today": "இன்று", "yesterday": "நேற்று", "week": "இந்த வாரம்", "last_week": "கடந்த வாரம்", "month": "இந்த மாதம்"}),
    ("te", "{when} {n} పేమెంట్లలో {amt} ఖర్చు చేశారు.", "{when} ఎలాంటి పేమెంట్లు లేవు.",
     {"today": "ఈ రోజు", "yesterday": "నిన్న", "week": "ఈ వారం", "last_week": "గత వారం", "month": "ఈ నెల"}),
    ("bn", "{when} {n}টি পেমেন্টে {amt} খরচ করেছেন।", "{when} কোনো পেমেন্ট নেই।",
     {"today": "আজ", "yesterday": "গতকাল", "week": "এই সপ্তাহে", "last_week": "গত সপ্তাহে", "month": "এই মাসে"}),
    ("gu", "{when} {n} પેમેન્ટમાં {amt} ખર્ચ કર્યા.", "{when} કોઈ પેમેન્ટ નથી.",
     {"today": "આજે", "yesterday": "ગઈકાલે", "week": "આ અઠવાડિયે", "last_week": "ગયા અઠવાડિયે", "month": "આ મહિને"}),
    ("kn", "{when} {n} ಪೇಮೆಂಟ್‌ಗಳಲ್ಲಿ {amt} ಖರ್ಚು ಮಾಡಿದ್ದೀರಿ.", "{when} ಯಾವುದೇ ಪೇಮೆಂಟ್ ಇಲ್ಲ.",
     {"today": "ಇಂದು", "yesterday": "ನಿನ್ನೆ", "week": "ಈ ವಾರ", "last_week": "ಕಳೆದ ವಾರ", "month": "ಈ ತಿಂಗಳು"}),
    ("ml", "{when} {n} പേയ്മെന്റുകളിൽ {amt} ചെലവാക്കി.", "{when} പേയ്മെന്റുകളൊന്നുമില്ല.",
     {"today": "ഇന്ന്", "yesterday": "ഇന്നലെ", "week": "ഈ ആഴ്ച", "last_week": "കഴിഞ്ഞ ആഴ്ച", "month": "ഈ മാസം"}),
]:
    _T[_code] = {**_T["en"], "spend": _spend, "none": _none, "top": "", "when": _when}


async def fallback_answer(s: vs.VoiceSession, text: str, lang: str) -> str:
    t = _T.get(lang, _T["en"])
    tl = (text or "").lower()
    if _PASS.search(tl):
        d = await tools.get_my_passes(s.customer_id, "active")
        return t["passes"].format(n=d.get("active", 0))
    if _RECENT.search(tl) and not _SPEND.search(tl):
        d = await tools.list_recent_payments(s.customer_id, 1)
        p = (d.get("payments") or [None])[0]
        if p:
            return t["recent"].format(amt=say_amount(p["amount_inr"], lang), shop=p["merchant_name"])
    period = next((p for p, rx in _PERIOD_WORDS if re.search(rx, tl, re.I)), "week")
    d = await tools.get_spend_summary(s.customer_id, period)
    when = t["when"][period]
    if not d.get("count"):
        return t["none"].format(when=when).capitalize()
    out = t["spend"].format(amt=say_amount(d["total_inr"], lang), n=d["count"], when=when)
    if d.get("top_merchants"):
        out += t["top"].format(shop=d["top_merchants"][0]["name"])
    return out[0].upper() + out[1:]


# ---------------------------------------------------------------- the turn
async def answer(s: vs.VoiceSession, history: list[dict]) -> dict:
    """history: OpenAI-style messages (user/assistant) as Dograh sends them; user text is RAW here."""
    t0 = time.perf_counter()
    s.turns += 1
    vs.publish(s, "thinking", {"turn": s.turns})
    pack = await _pack(s)
    allow = _allow_words(pack)

    convo, last_user_raw, last_red = [], "", None
    pii: dict[str, int] = {}
    for m in history[-8:]:
        role, content = m.get("role"), m.get("content")
        if isinstance(content, list):  # OpenAI content parts
            content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        content = str(content or "").strip()
        if role not in ("user", "assistant") or not content:
            continue
        if role == "user":
            r = redact(content, allow=allow)  # <-- PII leaves here; nothing below sees the raw text
            for k, v in r.counts.items():
                pii[k] = pii.get(k, 0) + v
            last_user_raw, last_red = content, r
            convo.append({"role": "user", "content": r.text})
        else:
            convo.append({"role": "assistant", "content": content})

    lang = detect_lang(last_user_raw) if last_user_raw else (s.lang or "en")
    s.lang = lang
    user_red = last_red.text if last_red else ""
    last_user_raw = ""  # drop the raw text as early as possible
    vs.publish(s, "user", {"text": user_red, "lang": lang, "pii": last_red.counts if last_red else {}})

    if not convo:  # Dograh asked for a greeting
        greet = {"hi": "नमस्ते! मैं पडोसी हूँ। अपने खर्च या पेमेंट के बारे में कुछ भी पूछिए।",
                 "en": "Hi! I'm Padosi. Ask me anything about your spending or payments."}.get(lang, "Hi! I'm Padosi. Ask me about your spending.")
        vs.publish(s, "reply", {"text": greet, "lang": lang})
        return {"text": greet, "lang": lang, "mode": "greeting"}

    now = dt.datetime.now(IST)
    sys_prompt = SYSTEM.format(today=now.strftime("%Y-%m-%d"), weekday=now.strftime("%A"), now=now.strftime("%H:%M"),
                               lang_name=LANG_NAMES.get(lang, "the customer's language"), script_hint=_SCRIPT_HINT.get(lang, ""))
    msgs = [{"role": "system", "content": sys_prompt}] + convo
    known: set[float] = set()  # ONLY this turn's tool results count for the number guard
    used_tools: list[str] = []
    mode, reply, llm_ms = "llm", "", 0.0
    try:
        deadline = time.perf_counter() + LLM_TIMEOUT
        for rnd in range(MAX_TOOL_ROUNDS + 1):
            left = deadline - time.perf_counter()
            if left < 1:
                raise TimeoutError("voice llm budget")
            t1 = time.perf_counter()
            resp = await asyncio.to_thread(llm.chat, msgs, tools=tools.SCHEMAS if rnd < MAX_TOOL_ROUNDS else None,
                                           tool_choice=("required" if rnd == 0 else "auto") if rnd < MAX_TOOL_ROUNDS else None, max_tokens=400, timeout=left)
            llm_ms += (time.perf_counter() - t1) * 1000
            msg = resp.choices[0].message
            calls = getattr(msg, "tool_calls", None) or []
            if not calls:
                reply = _clean(msg.content or "")
                break
            msgs.append({"role": "assistant", "content": msg.content or "",
                         "tool_calls": [{"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments}} for c in calls]})
            for c in calls:
                try:
                    args = json.loads(c.function.arguments or "{}")
                except ValueError:
                    args = {}
                vs.publish(s, "tool", {"name": c.function.name})
                out = await tools.call(s.customer_id, c.function.name, args)
                used_tools.append(c.function.name)
                _numbers(out, known)
                msgs.append({"role": "tool", "tool_call_id": c.id, "content": json.dumps(out, ensure_ascii=False)})
        if not reply:
            raise ValueError("empty reply")
        bad = [m for m in AMT_TOKEN.findall(reply) if round(float(m.replace(",", "")), 2) not in known]
        raw_digits = [d for d in re.findall(r"₹\s?([\d,]{3,})", reply) if round(float(d.replace(",", "")), 2) not in known]
        bare = [d for d in re.findall(r"(?<![\w:.,])(\d[\d,]*)(?![\w>])", AMT_TOKEN.sub(" ", reply))
                if int(d.replace(",", "")) >= 10 and round(float(d.replace(",", "")), 2) not in known]
        if bad or raw_digits or bare:
            raise ValueError(f"guard: numbers not in data {bad + raw_digits + bare}")
        reply = render_amounts(reply, lang)
        if "<<" in reply or ">>" in reply:
            raise ValueError("guard: unrendered token")
    except Exception as e:  # noqa: BLE001 - any LLM problem -> deterministic answer, the call never breaks
        mode = "fallback"
        log.warning("voice.llm_fallback %s: %s", type(e).__name__, str(e)[:160])
        try:
            reply = await fallback_answer(s, user_red, lang)
        except Exception:  # noqa: BLE001
            reply = _T.get(lang, _T["en"])["sorry"]

    total_ms = (time.perf_counter() - t0) * 1000
    log.info("voice.turn sid=%s turn=%d lang=%s pii=%s redacted=%r tools=%s mode=%s llm_ms=%.0f total_ms=%.0f reply=%r",
             s.session_id, s.turns, lang, pii, user_red if LOG_TEXT else "<off>", used_tools, mode, llm_ms, total_ms,
             reply if LOG_TEXT else "<off>")
    vs.publish(s, "reply", {"text": reply, "lang": lang, "mode": mode})
    return {"text": reply, "lang": lang, "mode": mode, "tools": used_tools, "pii": pii, "redacted": user_red,
            "llm_ms": round(llm_ms), "total_ms": round(total_ms)}
