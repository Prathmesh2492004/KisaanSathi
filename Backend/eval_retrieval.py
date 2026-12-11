"""
eval_retrieval.py

Checks retrieval quality: for each question, does the context sent to the
model contain the fact needed to answer it? Compares plain embedding search
with the hybrid (embedding + keyword) search used by rag_engine.py.

Runs offline: it needs the index from ingest.py but no Groq key.

Usage:
    python ingest.py          # if the index isn't built yet
    python eval_retrieval.py
"""

import os
import sys

# rag_engine creates the Groq client on import; retrieval doesn't call it.
os.environ.setdefault("GROQ_API_KEY", "not-needed-for-retrieval")

import rag_engine  # noqa: E402

# (question, text that must appear in the retrieved context to answer it)
EVAL_SET = [
    ("What is the MSP for soybean this year?", "4,892"),
    ("What is the support price for tur dal?", "7,550"),
    ("What price will the government pay for wheat?", "2,425"),
    ("Moong MSP rate", "8,682"),
    ("What is the MSP of chana?", "5,650"),
    ("Udid black gram minimum support price", "7,400"),
    ("How much premium do I pay for crop insurance on cotton?", "2% of sum insured"),
    ("Premium for rabi crops like wheat under PMFBY", "1.5% of sum insured"),
    ("What is the interest rate on Kisan Credit Card?", "7% per annum"),
    ("How often can I get my soil tested for free?", "once every 2 years"),
    ("How much pension will I get under PM Kisan Maandhan?", "3,000"),
    ("How much loan is waived under the Maharashtra loan waiver?", "2,00,000 per eligible"),
    ("Compensation if a farmer dies in an accident?", "Accidental death: Rs. 2,00,000"),
    ("Subsidy on drip irrigation for small farmers?", "55% subsidy"),
    ("What is the PM-KISAN helpline number?", "155261"),
    ("Kisan call centre phone number", "1800-180-1551"),
    ("How much money does Namo Shetkari give per year?", "6,000"),
    ("How is drought declared in Maharashtra?", "HOW DROUGHT IS DECLARED"),
]


def context_for(chunk_ids):
    return "\n".join(rag_engine._CHUNKS[c][0] for c in chunk_ids)


def evaluate(name, retrieve):
    misses = [q for q, fact in EVAL_SET if fact not in context_for(retrieve(q))]
    hits = len(EVAL_SET) - len(misses)
    print(f"{name:<34} {hits}/{len(EVAL_SET)} ({hits / len(EVAL_SET):.0%})")
    for q in misses:
        print(f"    miss: {q}")
    return hits


if __name__ == "__main__":
    n = rag_engine.VECTOR_K + rag_engine.KEYWORD_K
    evaluate(f"Embedding only, top {n}", lambda q: rag_engine.vector_search(q, n))
    hybrid = evaluate(
        f"Hybrid ({rag_engine.VECTOR_K} embedding + {rag_engine.KEYWORD_K} keyword)",
        rag_engine.retrieve_ids,
    )
    # Quality gate for CI: fail if the search used by the app finds fewer facts than this.
    minimum = int(os.getenv("MIN_HYBRID_HITS", "0"))
    if hybrid < minimum:
        print(f"FAIL: hybrid search found {hybrid}, the minimum is {minimum}")
        sys.exit(1)
