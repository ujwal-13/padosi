"""Compare PII redaction setups on samples.json.

Run from padosi-ai/agent:  .venv\\Scripts\\python ..\\voice\\redaction_eval\\run_eval.py [model ...]
Entity-level scores: a gold entity counts as caught if >= 60% of its characters are masked (any label);
a predicted span with no gold overlap is a false positive. "leaks" = gold entities with <60% masked.
"""
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "agent"))
from padosi_agent.voice.redact import redact  # noqa: E402

samples = json.loads((HERE / "samples.json").read_text(encoding="utf-8"))
models = sys.argv[1:] or ["off", "iiiorg/piiranha-v1-detect-personal-information"]


def evaluate(model: str):
    tp = fn = fp = 0
    per_lang: dict[str, list[int]] = {}
    leaks, fps, ms = [], [], []
    redact("warm up the model, my name is Asha", model_id=model)
    for s in samples:
        text = s["text"]
        t0 = time.perf_counter()
        r = redact(text, model_id=model)
        ms.append((time.perf_counter() - t0) * 1000)
        masked = [False] * len(text)
        for _, a, b in r.entities:
            for i in range(a, b):
                masked[i] = True
        gold_spans = []
        for g in s["entities"]:
            a = text.index(g["text"]); b = a + len(g["text"])
            gold_spans.append((a, b))
            cov = sum(masked[a:b]) / (b - a)
            lang = per_lang.setdefault(s["lang"], [0, 0, 0])
            if cov >= 0.6:
                tp += 1; lang[0] += 1
            else:
                fn += 1; lang[1] += 1
                leaks.append(f'{s["lang"]}: {g["label"]} "{g["text"]}" -> {r.text}')
        for label, a, b in r.entities:
            if not any(a < gb and b > ga for ga, gb in gold_spans):
                fp += 1
                per_lang.setdefault(s["lang"], [0, 0, 0])[2] += 1
                fps.append(f'{s["lang"]}: {label} "{text[a:b]}" in: {text}')
    p = tp / (tp + fp) if tp + fp else 1.0
    rcl = tp / (tp + fn) if tp + fn else 1.0
    ms.sort()
    return {"model": model, "tp": tp, "fn": fn, "fp": fp, "precision": round(p, 3), "recall": round(rcl, 3),
            "f1": round(2 * p * rcl / (p + rcl), 3) if p + rcl else 0, "p50_ms": round(ms[len(ms) // 2], 1),
            "p95_ms": round(ms[int(len(ms) * .95)], 1), "per_lang": per_lang, "leaks": leaks, "false_positives": fps}


results = []
for m in models:
    print(f"== {m}", flush=True)
    try:
        res = evaluate(m)
    except Exception as e:  # noqa: BLE001
        print("  failed:", type(e).__name__, str(e)[:200]); continue
    results.append(res)
    print(f"  P={res['precision']} R={res['recall']} F1={res['f1']} tp={res['tp']} fn={res['fn']} fp={res['fp']} "
          f"p50={res['p50_ms']}ms p95={res['p95_ms']}ms")
    for l in res["leaks"]:
        print("  LEAK", l)
    for l in res["false_positives"]:
        print("  FP  ", l)
out = HERE / "results.json"
prev = json.loads(out.read_text(encoding="utf-8")) if out.exists() else {}
prev.update({r["model"]: r for r in results})
out.write_text(json.dumps(prev, ensure_ascii=False, indent=1), encoding="utf-8")
