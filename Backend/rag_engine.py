"""
rag_engine.py

Core RAG logic: takes a farmer's question, retrieves the most relevant chunks
from the ChromaDB store built by ingest.py, and asks Groq to answer using only
that retrieved context.

Retrieval is hybrid: the top chunks by embedding similarity, plus the top
chunks by keyword (BM25) match. The embedding model is English-only, so it
misses Indian crop and scheme names such as "moong", "udid" or "karjmafi";
keyword search catches them. Measured with eval_retrieval.py.
"""

import logging
import math
import os
import re
from collections import Counter
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
import chromadb
from chromadb.utils import embedding_functions
from openai import OpenAI

load_dotenv()

CHROMA_DB_DIR = os.path.join(os.path.dirname(__file__), "chroma_db")
COLLECTION_NAME = "kisaan_schemes"
VECTOR_K = 3   # chunks taken from embedding search
KEYWORD_K = 2  # further chunks taken from keyword search (skipping duplicates)

# Groq retires models over time (llama-3.3-70b-versatile was shut down in
# Aug 2026), so the models are configurable. See console.groq.com/docs/models.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")       # writes answers
GROQ_FAST_MODEL = os.getenv("GROQ_FAST_MODEL", "openai/gpt-oss-20b")  # rewrites follow-ups

# When the documents don't cover something like "what should I sow now?",
# allow short general farming advice, clearly labelled. Scheme amounts,
# eligibility, prices and phone numbers always come from the documents only.
ALLOW_GENERAL_ADVICE = os.getenv("ALLOW_GENERAL_ADVICE", "true").lower() in ("1", "true", "yes")

HISTORY_TURNS = 6           # earlier messages used to understand follow-ups
HISTORY_CHARS = 1500        # each earlier message is cut to this length

_embedding_fn = embedding_functions.ONNXMiniLM_L6_V2()
_client = chromadb.PersistentClient(path=CHROMA_DB_DIR)
_collection = _client.get_collection(name=COLLECTION_NAME, embedding_function=_embedding_fn)

_groq_client = OpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
)

SYSTEM_PROMPT = """You are Kisaan Sahayak, a helpful assistant for farmers in Maharashtra, India.
{today}

Answer questions about government schemes, crop insurance, loans, MSP, crops and
where to get help, using the context given with the farmer's question. The context
comes from official scheme documents. Earlier messages in the conversation show
what the farmer means by words like "then", "that" or "same".

Facts from the documents:
- Scheme amounts, eligibility rules, deadlines, MSP and other prices, documents
  needed and phone numbers must come ONLY from the context. Never guess them.
- Each context block starts with the document and section it comes from, such as
  "[Minimum Support Price (MSP) ... > KHARIF 2025 MSP]". If the farmer asks about
  "now", "this year" or a season and the context has figures for another season,
  give the latest figure you have, say which season or year it is for, and tell
  them to confirm the current figure.
- Figures marked [VERIFY] may have changed: give them, but say they should be
  confirmed with the office or helpline. Don't copy the "[VERIFY]" tag itself.
{general_advice}
Language: reply in the language of the farmer's latest message. If they write in
Marathi, reply in Marathi; in Hindi, reply in Hindi (Devanagari script); in
English, reply in English. If they write Marathi or Hindi in English letters,
reply in the same style. Keep scheme names and numbers as they are.

Style: simple, clear and practical. Short sentences, no jargon. Use a short list
when there are steps or several options."""

GENERAL_ADVICE_ON = """
General farming advice:
- If the farmer asks something the context doesn't cover, such as which crop to
  sow this season, pest or water management, you may add short general advice
  for Maharashtra conditions under the heading "General advice (not from official
  documents)". Keep it brief, and suggest they confirm with their nearest Krishi
  Vigyan Kendra (KVK) or agriculture officer.
- Never put scheme amounts, eligibility, deadlines, prices or phone numbers in
  general advice.
- If neither the context nor general farming knowledge can answer, say you don't
  have that information and suggest their nearest Krishi Vigyan Kendra or helpline.
"""

GENERAL_ADVICE_OFF = """
If the context doesn't contain the answer, say you don't have that information and
suggest the farmer contact their nearest Krishi Vigyan Kendra or the helpline.
"""

REWRITE_PROMPT = """You write search queries for a document search about government schemes,
crop insurance, loans, MSP prices and crops for farmers in Maharashtra, India.
{today}

Rewrite the farmer's latest message as ONE standalone search query in English:
- Use the earlier messages to replace words like "then", "that", "it" or "same"
  with what they refer to.
- Replace "now", "this season" or "this year" with the actual month, season and year.
- Translate Marathi, Hindi or other languages into English. Keep crop and scheme
  names as they are (e.g. moong, tur, karjmafi, PM-KISAN, PMFBY).
- Output only the query, with no explanation."""


# ---- Date and season ---------------------------------------------------------

_IST = timezone(timedelta(hours=5, minutes=30))


def today_line(now=None):
    """One sentence with today's date in India and the farming season, so
    "now" and "this year" mean something to the model."""
    now = now or datetime.now(_IST)
    month = now.month
    if 6 <= month <= 9:
        season = "the Kharif season (sowing June-July, harvest September-November)"
    elif month >= 10 or month == 1:
        season = "the Rabi season (sowing October-December, harvest February-April)"
    else:
        season = "the end of the Rabi season (harvest February-April) and the summer (Zaid) season"
    return f"Today is {now.day} {now.strftime('%B %Y')}. In Maharashtra this is {season}."


# ---- Keyword (BM25) index over the same chunks -------------------------------

_STOPWORDS = set(
    "a an the is are was what how much many do does i my me for of on in to and "
    "or be will can get any this that with from per under by at it as".split()
)


def _tokens(text):
    return [t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _STOPWORDS]


_all = _collection.get(include=["documents", "metadatas"])
_CHUNK_IDS = _all["ids"]
_CHUNKS = dict(zip(_CHUNK_IDS, zip(_all["documents"], _all["metadatas"])))
_CHUNK_TF = [Counter(_tokens(doc)) for doc in _all["documents"]]
_CHUNK_LEN = [sum(tf.values()) for tf in _CHUNK_TF]
_AVG_LEN = sum(_CHUNK_LEN) / max(len(_CHUNK_LEN), 1)
_DOC_FREQ = Counter(term for tf in _CHUNK_TF for term in tf)


def keyword_search(query, n, k1=1.5, b=0.75):
    """Chunk ids ranked by BM25 score for the query's words."""
    total = len(_CHUNK_IDS)
    scored = []
    for idx, tf in enumerate(_CHUNK_TF):
        score = 0.0
        for term in _tokens(query):
            if term in tf:
                idf = math.log(1 + (total - _DOC_FREQ[term] + 0.5) / (_DOC_FREQ[term] + 0.5))
                norm = tf[term] + k1 * (1 - b + b * _CHUNK_LEN[idx] / _AVG_LEN)
                score += idf * tf[term] * (k1 + 1) / norm
        if score > 0:
            scored.append((score, idx))
    scored.sort(reverse=True)
    return [_CHUNK_IDS[idx] for _, idx in scored[:n]]


def vector_search(query, n):
    """Chunk ids ranked by embedding similarity."""
    return _collection.query(query_texts=[query], n_results=n)["ids"][0]


def retrieve_ids(query, vector_k=VECTOR_K, keyword_k=KEYWORD_K):
    """Top `vector_k` chunks by embedding, then the best `keyword_k` keyword
    matches that aren't already included."""
    ids = vector_search(query, vector_k)
    for chunk_id in keyword_search(query, vector_k + keyword_k + 5):
        if len(ids) >= vector_k + keyword_k:
            break
        if chunk_id not in ids:
            ids.append(chunk_id)
    return ids


def retrieve_context(query):
    """Return the retrieved chunks formatted with their source filename, plus
    a list of unique source files used."""
    context_blocks = []
    sources = []
    for chunk_id in retrieve_ids(query):
        chunk, meta = _CHUNKS[chunk_id]
        context_blocks.append(f"[Source: {meta['source']}]\n{chunk}")
        if meta["source"] not in sources:
            sources.append(meta["source"])

    return "\n\n---\n\n".join(context_blocks), sources


# ---- Answering ---------------------------------------------------------------

log = logging.getLogger("kisaansathi")


def _complete(model, messages, max_tokens):
    extra = {}
    if model.startswith("openai/gpt-oss"):
        # Reasoning model: keep reasoning short so it doesn't use up the
        # token budget meant for the answer.
        extra["reasoning_effort"] = "low"
    response = _groq_client.chat.completions.create(
        model=model, max_tokens=max_tokens, messages=messages, **extra
    )
    return (response.choices[0].message.content or "").strip()


def clean_history(history):
    """Keep the last few user/assistant messages, each cut to a safe length."""
    turns = [
        {"role": t["role"], "content": str(t["content"])[:HISTORY_CHARS]}
        for t in (history or [])
        if t.get("role") in ("user", "assistant") and str(t.get("content", "")).strip()
    ]
    return turns[-HISTORY_TURNS:]


def needs_rewrite(question, history):
    """A follow-up needs the conversation to make sense, and a question that
    isn't in English needs translating before searching English documents."""
    return bool(history) or not question.isascii()


def search_query_for(question, history, today):
    """Turn a follow-up or non-English question into a standalone English
    search query. Falls back to the question itself if the call fails."""
    if not needs_rewrite(question, history):
        return question
    conversation = "\n".join(f"{t['role'].capitalize()}: {t['content']}" for t in history)
    prompt = (
        (f"Earlier messages:\n{conversation}\n\n" if conversation else "")
        + f"Farmer's latest message: {question}\n\nSearch query:"
    )
    try:
        query = _complete(
            GROQ_FAST_MODEL,
            [
                {"role": "system", "content": REWRITE_PROMPT.format(today=today)},
                {"role": "user", "content": prompt},
            ],
            max_tokens=400,
        )
    except Exception:
        log.exception("Query rewrite failed; searching with the original question")
        return question
    query = query.strip().strip('"').splitlines()[0].strip() if query.strip() else ""
    return query or question


def answer_question(question, history=None):
    """Full RAG pipeline: understand the question in the context of the
    conversation, retrieve relevant chunks, then ask Groq to answer grounded
    in them. Returns the answer text, the source files and the search query."""
    history = clean_history(history)
    today = today_line()

    search_query = search_query_for(question, history, today)
    context, sources = retrieve_context(search_query)

    system = SYSTEM_PROMPT.format(
        today=today,
        general_advice=GENERAL_ADVICE_ON if ALLOW_GENERAL_ADVICE else GENERAL_ADVICE_OFF,
    )
    user_message = f"""Context:
{context}

Farmer's question: {question}"""
    if search_query != question:
        user_message += f"\n(Understood as: {search_query})"

    answer_text = _complete(
        GROQ_MODEL,
        [{"role": "system", "content": system}, *history, {"role": "user", "content": user_message}],
        max_tokens=2048,
    )
    if not answer_text:
        raise RuntimeError("The model returned an empty answer")

    return {"answer": answer_text, "sources": sources, "search_query": search_query}
