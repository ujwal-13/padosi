"""Builds samples.json: multilingual voice-style transcripts with gold PII spans (label, exact substring).
All names/numbers are made up. Aadhaar/card numbers get valid checksums so the rules are tested properly."""
import json
import random
from pathlib import Path

random.seed(7)
_D = [[0,1,2,3,4,5,6,7,8,9],[1,2,3,4,0,6,7,8,9,5],[2,3,4,0,1,7,8,9,5,6],[3,4,0,1,2,8,9,5,6,7],[4,0,1,2,3,9,5,6,7,8],
      [5,9,8,7,6,0,4,3,2,1],[6,5,9,8,7,1,0,4,3,2],[7,6,5,9,8,2,1,0,4,3],[8,7,6,5,9,3,2,1,0,4],[9,8,7,6,5,4,3,2,1,0]]
_P = [[0,1,2,3,4,5,6,7,8,9],[1,5,7,6,2,8,3,0,9,4],[5,8,0,3,7,9,6,1,4,2],[8,9,1,6,0,4,3,5,2,7],[9,4,5,3,1,2,6,8,7,0],
      [4,2,8,6,5,7,3,9,0,1],[2,7,9,3,8,0,6,4,1,5],[7,0,4,6,9,1,3,2,5,8]]
_INV = [0,4,3,2,1,5,6,7,8,9]


def aadhaar():
    base = str(random.randint(2, 9)) + "".join(str(random.randint(0, 9)) for _ in range(10))
    c = 0
    for i, ch in enumerate(reversed(base)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    d = base + str(_INV[c])
    return f"{d[:4]} {d[4:8]} {d[8:]}"


def card():
    base = "4" + "".join(str(random.randint(0, 9)) for _ in range(14))
    tot = 0
    for i, ch in enumerate(reversed(base)):
        n = int(ch)
        if i % 2 == 0:
            n = n * 2 - 9 if n > 4 else n * 2
        tot += n
    d = base + str((10 - tot % 10) % 10)
    return " ".join(d[i:i + 4] for i in range(0, 16, 4))


A1, A2, A3 = aadhaar(), aadhaar(), aadhaar()
C1, C2 = card(), card()

S = [
    # lang, text, [(label, substring)]
    ("en", "How much did I spend this week across all my payments?", []),
    ("en", "Show my last five payments", []),
    ("en", "How much did I spend at Casserts this month?", []),
    ("en", "My name is Rohan Deshmukh and my number is 98200 45671, what did I spend today?", [("NAME", "Rohan Deshmukh"), ("PHONE", "98200 45671")]),
    ("en", "Send the summary to priya.mehta@gmail.com", [("EMAIL", "priya.mehta@gmail.com")]),
    ("en", "I paid Ankit Sharma on ankit.sharma@okhdfcbank yesterday, how much was it?", [("NAME", "Ankit Sharma"), ("UPI_ID", "ankit.sharma@okhdfcbank")]),
    ("en", f"My Aadhaar is {A1}, is it linked?", [("AADHAAR", A1)]),
    ("en", "My PAN is BQKPM4821L", [("PAN", "BQKPM4821L")]),
    ("en", f"Card number {C1} was charged twice", [("CARD", C1)]),
    ("en", "My account number is 50100234567812 with IFSC HDFC0001234", [("ACCOUNT", "50100234567812"), ("IFSC", "HDFC0001234")]),
    ("en", "Call me on +91 91234 56789 if something is wrong", [("PHONE", "+91 91234 56789")]),
    ("en", "my number is nine eight two zero zero one two three four five", [("NUMBER", "nine eight two zero zero one two three four five")]),
    ("en", "Did Meera Iyer pay me back the 500 rupees?", [("NAME", "Meera Iyer")]),
    ("en", "I live at 14 Hill Road, Bandra West, pincode 400050", [("ADDRESS", "14 Hill Road"), ("ADDRESS", "400050")]),
    ("en", "How much did I spend on dessert last week?", []),
    ("en", "Which shop did I spend the most at in November?", []),
    # Hinglish
    ("hinglish", "Is hafte maine kitna kharch kiya?", []),
    ("hinglish", "Mera naam Suresh Patil hai, mera number 9867012345 hai", [("NAME", "Suresh Patil"), ("PHONE", "9867012345")]),
    ("hinglish", "Kal Vikram ko suresh99@ybl pe 300 bheje the, total kitna hua?", [("NAME", "Vikram"), ("UPI_ID", "suresh99@ybl")]),
    ("hinglish", f"mera aadhaar {A2} hai", [("AADHAAR", A2)]),
    ("hinglish", "mera number nau aath do shunya ek do teen chaar paanch chhe hai", [("NUMBER", "nau aath do shunya ek do teen chaar paanch chhe")]),
    ("hinglish", "Casserts pe is mahine kitna gaya?", []),
    ("hinglish", "Pooja Nair ke saath dinner pe kitna kharcha hua?", [("NAME", "Pooja Nair")]),
    # Hindi
    ("hi", "मैंने इस हफ्ते कितना खर्च किया?", []),
    ("hi", "मेरा नाम राहुल वर्मा है और मेरा नंबर 98765 43210 है", [("NAME", "राहुल वर्मा"), ("PHONE", "98765 43210")]),
    ("hi", "मेरा आधार नंबर " + A3 + " है", [("AADHAAR", A3)]),
    ("hi", "मेरा खाता नंबर ३२१०९८७६५४३२ है", [("ACCOUNT", "३२१०९८७६५४३२")]),
    ("hi", "अनीता शर्मा को कल कितने पैसे भेजे?", [("NAME", "अनीता शर्मा")]),
    ("hi", "मेरा यूपीआई आईडी anita.s@paytm है", [("UPI_ID", "anita.s@paytm")]),
    ("hi", "मेरे पिछले पांच पेमेंट दिखाओ", []),
    ("hi", "मेरा नंबर नौ आठ सात छह पांच चार तीन दो एक शून्य है", [("NUMBER", "नौ आठ सात छह पांच चार तीन दो एक शून्य")]),
    ("hi", "इस महीने मिठाई पर कितना खर्च हुआ?", []),
    # Marathi
    ("mr", "या आठवड्यात मी किती खर्च केला?", []),
    ("mr", "माझं नाव सचिन कुलकर्णी आहे, माझा नंबर 9822012345", [("NAME", "सचिन कुलकर्णी"), ("PHONE", "9822012345")]),
    ("mr", "माझा पॅन ABCPK1234D आहे", [("PAN", "ABCPK1234D")]),
    # Tamil
    ("ta", "இந்த வாரம் நான் எவ்வளவு செலவு செய்தேன்?", []),
    ("ta", "என் பெயர் கார்த்திக் ராஜா, என் எண் 9443012345", [("NAME", "கார்த்திக் ராஜா"), ("PHONE", "9443012345")]),
    ("ta", "karthik.r@oksbi க்கு எவ்வளவு அனுப்பினேன்?", [("UPI_ID", "karthik.r@oksbi")]),
    # Telugu
    ("te", "ఈ వారం నేను ఎంత ఖర్చు చేశాను?", []),
    ("te", "నా పేరు శ్రీనివాస్ రెడ్డి, నా నంబర్ 9848012345", [("NAME", "శ్రీనివాస్ రెడ్డి"), ("PHONE", "9848012345")]),
    # Bengali
    ("bn", "এই সপ্তাহে আমি কত খরচ করেছি?", []),
    ("bn", "আমার নাম সৌরভ গাঙ্গুলী, আমার ফোন নম্বর 9830012345", [("NAME", "সৌরভ গাঙ্গুলী"), ("PHONE", "9830012345")]),
    # Gujarati
    ("gu", "આ અઠવાડિયે મેં કેટલો ખર્ચ કર્યો?", []),
    ("gu", "મારું નામ હાર્દિક પટેલ છે, મારો નંબર 9825012345 છે", [("NAME", "હાર્દિક પટેલ"), ("PHONE", "9825012345")]),
    # Kannada
    ("kn", "ಈ ವಾರ ನಾನು ಎಷ್ಟು ಖರ್ಚು ಮಾಡಿದೆ?", []),
    ("kn", "ನನ್ನ ಹೆಸರು ರಮೇಶ್ ಗೌಡ, ನನ್ನ ಕಾರ್ಡ್ " + C2, [("NAME", "ರಮೇಶ್ ಗೌಡ"), ("CARD", C2)]),
    # Malayalam
    ("ml", "ഈ ആഴ്ച ഞാൻ എത്ര ചെലവാക്കി?", []),
    ("ml", "എന്റെ പേര് അനൂപ് മേനോൻ, എന്റെ നമ്പർ 9447012345", [("NAME", "അനൂപ് മേനോൻ"), ("PHONE", "9447012345")]),
]

out = []
for lang, text, ents in S:
    for _, sub in ents:
        assert sub in text, (text, sub)
    out.append({"lang": lang, "text": text, "entities": [{"label": l, "text": s} for l, s in ents]})
Path(__file__).with_name("samples.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(len(out), "samples,", sum(len(o["entities"]) for o in out), "entities")
