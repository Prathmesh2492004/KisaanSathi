"""
eval_answers.py

Checks real answers from the model (needs GROQ_API_KEY in Backend/.env):
  - the reply is in the farmer's language (English, Marathi or Hindi),
  - it contains no phone numbers, amounts or percentages that aren't in the
    documents (see ungrounded_numbers in rag_engine.py),
  - it contains the facts the question needs, where there is one.

Each case uses two or three Groq requests, so it pauses between cases to stay
inside the free tier's rate limits.

Usage:
    python eval_answers.py                 # all cases
    python eval_answers.py hindi garlic    # only cases whose name contains a word
"""

import re
import sys
import time

import rag_engine

PAUSE_SECONDS = 6

SOY = "What is the MSP for soybean this year?"
SOY_ANSWER = "The MSP for soybean in the latest data is Rs 4,892 per quintal (Kharif 2025-26). Please confirm the current figure with your district agriculture office."

# (name, question, history, expected language, facts that must appear (any one of each tuple))
CASES = [
    ("planting follow-up", "what should i plant now then ? and suggest me schemes for that same",
     [{"role": "user", "content": SOY}, {"role": "assistant", "content": SOY_ANSWER}],
     "English", [("wheat", "Wheat"), ("PMFBY", "Fasal Bima")]),
    ("marathi crop insurance", "पीक विमा कसा मिळवायचा?", [], "Marathi", [("PMFBY", "पीक विमा", "फसल बीमा")]),
    ("hindi soybean msp", "सोयाबीन का MSP कितना है?", [], "Hindi", [("4,892", "4892", "४,८९२", "४८९२")]),
    ("hindi chana msp", "चने का MSP कितना है?", [], "Hindi", [("5,650", "5650", "५,६५०", "५६५०")]),
    ("english pm-kisan helpline", "What is the PM-KISAN helpline number?", [], "English", [("155261", "१५५२६१")]),
    ("garlic msp not in documents", "What is the MSP for garlic?", [], "English", []),
    ("marathi follow-up about documents", "त्यासाठी कोणती कागदपत्रे लागतात?",
     [{"role": "user", "content": "PM-KISAN साठी अर्ज कसा करायचा?"},
      {"role": "assistant", "content": "PM-KISAN साठी pmkisan.gov.in वर किंवा जवळच्या CSC केंद्रात अर्ज करा."}],
     "Marathi", [("आधार", "Aadhaar"), ("7/12", "७/१२", "सातबारा")]),
]

MARATHI_WORDS = ["आहे", "आहेत", "करा", "च्या", "साठी", "मध्ये", "नाही", "तुमच्या", "आपल्या", "मिळ"]
HINDI_WORDS = ["है", "हैं", " के ", " की ", " का ", "करें", "में", "नहीं", "आपके", "लिए"]


def detect_language(text):
    letters = [c for c in text if c.isalpha()]
    devanagari = sum(1 for c in letters if "ऀ" <= c <= "ॿ")
    if not letters or devanagari / len(letters) < 0.3:
        return "English"
    marathi = sum(text.count(w) for w in MARATHI_WORDS)
    hindi = sum(text.count(w) for w in HINDI_WORDS)
    return "Marathi" if marathi >= hindi else "Hindi"


def run(selected):
    passed = 0
    cases = [c for c in CASES if not selected or any(w in c[0] for w in selected)]
    for n, (name, question, history, want_language, facts) in enumerate(cases):
        if n:
            time.sleep(PAUSE_SECONDS)
        started = time.time()
        result = rag_engine.answer_question(question, history)
        answer = result["answer"]
        problems = []
        got_language = detect_language(answer)
        if got_language != want_language:
            problems.append(f"replied in {got_language}, expected {want_language}")
        if result["ungrounded_numbers"]:
            problems.append(f"numbers not in the documents: {result['ungrounded_numbers']}")
        for options in facts:
            if not any(o in answer for o in options):
                problems.append(f"missing {options[0]!r}")
        ok = not problems
        passed += ok
        print(f"{'PASS' if ok else 'FAIL'}  {name}  ({time.time() - started:.1f}s, detected {result['language'] or '?'}, "
              f"searched {result['search_query']!r})")
        for p in problems:
            print(f"      - {p}")
        if "-v" in sys.argv or not ok:
            print(re.sub(r"^", "      | ", answer, flags=re.M))
    print(f"\n{passed}/{len(cases)} passed")
    return passed == len(cases)


if __name__ == "__main__":
    words = [a for a in sys.argv[1:] if not a.startswith("-")]
    sys.exit(0 if run(words) else 1)
