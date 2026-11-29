# PII redactor evaluation (2026-11-29)

Set: `samples.json` (built by `make_samples.py`): 48 voice-style transcripts in English, Hinglish, Hindi, Marathi,
Tamil, Telugu, Bengali, Gujarati, Kannada and Malayalam, with 45 gold PII entities: names (14), Indian mobile numbers,
UPI IDs, Aadhaar (valid Verhoeff), PAN, card numbers (valid Luhn), bank account + IFSC, email, spoken digit
strings ("nine eight two…", "nau aath do…", "नौ आठ सात…"), street address and pincode. 17 samples have no PII
(they measure false positives on ordinary spend questions).

Scoring (`run_eval.py`): an entity is caught when ≥60% of its characters are masked; a masked span that
overlaps no gold entity is a false positive. CPU, Windows laptop, after warm-up.

| Setup (rules always on) | Precision | Recall | F1 | p50 / p95 latency |
|---|---|---|---|---|
| Rules only (no model) | 1.000 | 0.667 | 0.800 | 0.1 / 0.1 ms |
| **+ Babelscape/wikineural-multilingual-ner** (chosen) | **0.978** | **1.000** | **0.989** | 110 / 184 ms |
| + iiiorg/piiranha-v1-detect-personal-information | 0.900 | 0.800 | 0.847 | 350 / 503 ms |
| + ai4privacy/llama-ai4privacy-multilingual-categorical-anonymiser-openpii | 0.968 | 0.667 | 0.789 | 170 / 310 ms |
| + ai4bharat/IndicNER | — | — | — | gated repo (needs an HF login + access request), not scored |

Findings
- **The rules catch every number-shaped identifier** (phone, UPI, Aadhaar, PAN, card, account, IFSC, email, pincode,
  spoken digits) with no false positives; checksums (Verhoeff, Luhn) keep amounts and dates from being masked.
- **Names need the model.** wikineural (mBERT, multilingual Wikipedia NER) found every name in all 10 languages,
  including the Indic scripts. piiranha misses Indic-script names and splits Latin names; it also masks whole Hinglish
  phrases ("hafte maine kitna kharch kiya") as names. ai4privacy missed most names here.
- The one false positive with wikineural is the shop name "Casserts" in Hinglish. In the live agent the customer's own
  shop names (from their payments) are an allow-list, so this case is kept as-is in production.
- Caveat: 48 hand-written samples, not a benchmark. Real STT output (lower-case, no punctuation, misspelled names) will be
  harder; the rules don't depend on casing, the model somewhat does.

Raw results: `results.json` (per language, every leak and false positive).
Runtime: `padosi-ai/agent/padosi_agent/voice/redact.py` (`VOICE_NER_MODEL`, default wikineural; `off` = rules only).
