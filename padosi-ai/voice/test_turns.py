"""Runs voice turns against the dev agent and checks every spoken amount against the backend.
Usage (from padosi-ai/agent):  .venv\\Scripts\\python ..\\voice\\test_turns.py [agent_url]
"""
import json
import sys
import time

import httpx

AGENT = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8022").rstrip("/")
BACKEND = "http://127.0.0.1:3000"
CID = "C900001"

QUESTIONS = [
    ("en", "How much did I spend this week across all my payments?", "week"),
    ("hi", "मैंने इस हफ्ते कितना खर्च किया?", "week"),
    ("hinglish", "aaj maine kitna kharch kiya?", "today"),
    ("mr", "या महिन्यात मी किती खर्च केला?", "month"),
    ("ta", "இந்த வாரம் நான் எவ்வளவு செலவு செய்தேன்?", "week"),
    ("te", "ఈ నెల నేను ఎంత ఖర్చు చేశాను?", "month"),
    ("bn", "আজ আমি কত খরচ করেছি?", "today"),
    ("gu", "આ અઠવાડિયે મેં કેટલો ખર્ચ કર્યો?", "week"),
    ("kn", "ಈ ತಿಂಗಳು ನಾನು ಎಷ್ಟು ಖರ್ಚು ಮಾಡಿದೆ?", "month"),
    ("ml", "ഈ ആഴ്ച ഞാൻ എത്ര ചെലവാക്കി?", "week"),
    ("en", "How much did I spend on dessert this month?", None),
    ("en", "What were my last three payments?", None),
    ("hi", "मेरे पास कितने पडोसी पास हैं?", None),
    ("en", "My name is Rohan and my number is 98200 45671. How much did I spend at Casserts this week?", None),
    ("en", "Can you check my HDFC bank balance?", None),
]

c = httpx.Client(timeout=40)
tok = c.post(f"{AGENT}/voice/session", headers={"X-Customer-Id": CID}, json={"demo": True}).json()["token"]
rows = []
for lang, q, period in QUESTIONS:
    t0 = time.time()
    r = c.post(f"{AGENT}/voice/ask", json={"token": tok, "text": q}).json()
    truth = None
    if period:
        truth = c.get(f"{BACKEND}/me/spend", params={"period": period}, headers={"X-Customer-Id": CID}).json()["total_inr"]
    rows.append({"lang": lang, "q": q, "reply": r.get("text"), "detected": r.get("lang"), "mode": r.get("mode"),
                 "tools": r.get("tools"), "pii": r.get("pii"), "redacted": r.get("redacted"), "backend_total": truth,
                 "secs": round(time.time() - t0, 1)})
    print(json.dumps(rows[-1], ensure_ascii=False), flush=True)
c.delete(f"{AGENT}/voice/session/{tok.split('.')[0]}", params={"token": tok})
