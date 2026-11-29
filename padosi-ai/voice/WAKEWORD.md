# Wake word: "Paytm" / "Hey Paytm"

**Engine:** [Vosk](https://alphacephei.com/vosk/) (Apache-2.0), model `vosk-model-small-en-in-0.4`
(Indian English, 16 kHz, ~55 MB on disk), running fully on the phone. The Kotlin code is in
`app/android/app/src/main/kotlin/com/padosi/padosi_app/WakeWordPlugin.kt`, the Dart API in
`app/lib/features/voice/wake_word.dart`.

**Why Vosk:**
- Porcupine needs an AccessKey and an online-trained `.ppn` per keyword, and its licence is
  per-user. That doesn't work for an offline demo.
- openWakeWord needs a custom-trained ONNX or TFLite model for "Paytm" plus a TFLite runtime
  on Android. We didn't have time to train one.
- Vosk comes with an Indian-English acoustic model and a runtime grammar. We can define the
  keyword as text with no training, and the same grammar test on the PC carries over 1:1 to
  Android.

## Detection rule

"paytm" is not in the model's vocabulary, so the keyword is spelled `pay t m` / `p t m`.

1. **Grammar:** the keyword plus about 60 distractor words and phrases. Look-alikes such as
   "pay time", "pay them", "pay team", "paid him", "pm", "p t a", "peter" and common filler
   words then decode as themselves instead of the keyword. `[unk]` catches everything else.
   The full list is `GRAMMAR` in `WakeWordPlugin.kt`.
2. **Anchor:** the keyword must start a Vosk utterance (after a pause):
   `^([unk] )?((hey |he |a )?(pay|p|p p) t m|hey pay team)\b`
3. **Follower check:** a *partial* result fires once one more word follows the keyword. A
   *final* result (endpoint) fires on the keyword alone. If the next word is
   `meeting`/`meet`, it doesn't fire ("PTM meeting").
4. After it fires: emit `wake`, then capture the question until 700 ms of silence (RMS VAD).
   It gives up after 1.5 s if no speech follows, and stops at 8 s at most. The WAV starts at
   the beginning of the utterance that contained the wake word.

## Results on the PC test set

The test set is `ww/*.wav`: Sarvam TTS, 6 Indian-accent speakers. There are 30 positives
(Paytm / Hey Paytm / पेटीएम, alone and followed by a question) and 54 negatives (look-alikes
plus normal questions).

| Rule | Detected (of 30) | False accepts (of 54) |
|---|---|---|
| Grammar `pay t m` + `[unk]` only, match anywhere | 30 | 27 |
| Same, plus word-confidence ≥ 0.7 | 24 | 11 |
| Distractor grammar, match `pay t m` anywhere | 17 | 0 |
| **Distractor grammar + `p t m` variants + anchor + follower check (shipped)** | **28 (FR 6.7%)** | **1 (FA 1.9%)** |

- **Remaining misses:** one speaker says "Paytm, …" as "pay team …" (2 clips).
- **Remaining false accept:** one speaker's "PTM meeting" fires on a partial result.

## Limits

- **Foreground only.** The listener stops in `MainActivity.onPause`. It doesn't run as a
  background service.
- **Synthetic test voices.** All the numbers above come from TTS voices. Real voices, noise
  and far-field mics are untested. Expect lower recall and some false accepts from the TV.
- **Utterance start only.** Because of the anchor, "...and then Paytm" mid-sentence won't
  fire. Pause before saying the keyword.
- **Model unpacking.** The model (~55 MB) is copied from APK assets to `filesDir` on
  first start, which takes a few seconds. Nothing else is written to disk, and no audio leaves
  the phone.
